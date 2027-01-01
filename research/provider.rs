//! Host process. The operator supplies a private ZeroClaw config, the broker
//! supplies bounded messages. There is deliberately no HTTP or provider switch.
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use std::path::PathBuf;
use std::time::Duration;
use zeroclaw_api::model_provider::{
    ChatMessage, ChatRequest, GenerationAttemptBudget, ModelProvider, ToolRoundPolicy,
};
use zeroclaw_api::tool::ToolSpec;
use zeroclaw_config::schema::{Config, set_runtime_proxy_config};
use zeroclaw_providers::create_model_provider_from_ref_with_model;
use zeroclaw_providers::multimodal::strip_media_markers;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    system: String,
    context: Value,
    tools: Vec<ToolSpec>,
}

struct Inference {
    provider: Box<dyn ModelProvider>,
    model: String,
    temperature: Option<f64>,
    reference: String,
}

impl Inference {
    async fn load() -> Result<Self> {
        let path = PathBuf::from(std::env::args_os().nth(1).context("config")?);
        let dir = path.parent().context("directory")?;
        let body = std::fs::read_to_string(&path)?;
        let config = Config::prepare_from_migrated_toml(&body, &path, &dir.join("data")).await?;
        let agent = config.agents.get("research").context("agent")?;
        ensure!(agent.enabled);
        ensure!(!config.multimodal.allow_remote_fetch);
        let (_, _, entry) = config
            .resolved_model_provider_for_agent("research")
            .context("alias")?;
        ensure!(matches!(entry.max_tokens, Some(1..=1024)));
        set_runtime_proxy_config(config.proxy.clone());
        let reference = agent.model_provider.to_string();
        let resolved = create_model_provider_from_ref_with_model(&config, &reference)?;
        let model = resolved.model.context("model")?;
        ensure!(
            resolved
                .provider
                .capabilities_for_model(&model)
                .native_tool_calling
        );
        Ok(Self {
            provider: resolved.provider,
            model,
            temperature: entry.temperature,
            reference,
        })
    }

    async fn infer(&self, input: Input) -> Result<Value> {
        ensure!(input.tools.len() <= 2);
        let context = input.context.to_string();
        ensure!(strip_media_markers(&context) == context);
        let messages = [
            ChatMessage::system(input.system),
            ChatMessage::user(context),
        ];
        let specs = input.tools;
        let mut request = ChatRequest::new(&messages);
        if !specs.is_empty() {
            request = request.with_tools(&specs);
        }
        let reply = self
            .provider
            .chat_with_attempt_budget(
                request,
                &self.model,
                self.temperature,
                ToolRoundPolicy::Single,
                &GenerationAttemptBudget::new(1),
            )
            .await?;
        ensure!(reply.tool_calls.len() <= 1);
        let usage = reply.usage.context("usage")?;
        let tokens = usage.provider_total_tokens.unwrap_or_default().max(
            usage
                .input_tokens
                .unwrap_or_default()
                .saturating_add(usage.output_tokens.unwrap_or_default()),
        );
        ensure!(tokens > 0);
        if let Some(call) = reply.tool_calls.first() {
            ensure!(specs.iter().any(|t| t.name == call.name) && call.arguments.len() <= 1024);
            let args: Value = serde_json::from_str(&call.arguments)?;
            Ok(json!({"tokens":tokens,"name":call.name,"args":args}))
        } else {
            let answer = reply.text.context("empty")?;
            ensure!(answer.len() <= 1024);
            let selection: Value = serde_json::from_str(&answer)?;
            Ok(json!({"tokens":tokens,"selection":selection}))
        }
    }
}

fn send(value: Value) -> Result<()> {
    writeln!(io::stdout(), "{}", value)?;
    io::stdout().flush()?;
    Ok(())
}

async fn run() -> Result<()> {
    let service = Inference::load().await?;
    send(json!({"ready":true,"reference":service.reference,"model":service.model}))?;
    loop {
        let mut line = String::new();
        if io::stdin().lock().take(65536).read_line(&mut line)? == 0 {
            break;
        }
        ensure!(line.ends_with('\n'));
        let input = serde_json::from_str(&line)?;
        let out = match tokio::time::timeout(Duration::from_secs(65), service.infer(input)).await {
            Ok(Ok(response)) => response,
            Ok(Err(_)) => json!({"error":"MODEL_UNAVAILABLE"}),
            Err(_) => json!({"error":"TIMEOUT"}),
        };
        send(out)?;
    }
    Ok(())
}

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() {
    if run().await.is_err() {
        std::process::exit(1);
    }
}
