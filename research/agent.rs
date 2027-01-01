// Built as an additional binary target of the pinned, unmodified kernel.
use anyhow::{Result, ensure};
use async_trait::async_trait;
use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use std::sync::Arc;
use zeroclaw_api::{
    attribution::{Attributable, ModelProviderKind, ProviderKind, Role, ToolKind},
    ingress::TurnOrigin,
    memory_traits::Memory,
    model_provider::{ChatRequest, ChatResponse, ModelProvider, ToolCall},
    tool::{Tool, ToolResult},
};
use zeroclaw_config::{
    multi_agent::{AgentMemoryConfig, AgentWorkspaceConfig, MemoryBackendKind},
    schema::*,
};
use zeroclaw_kernel::{
    agent::{loop_::AgentRunOverrides, run_with_capabilities},
    composition::*,
};

const ID: &str = "research";
const NAMES: [&str; 2] = ["search_index", "read_result"];

// One outstanding operation. EOF, oversized input and provider errors terminate the turn.
fn exchange(request: Value) -> Result<Value> {
    println!("{}", request);
    io::stdout().flush()?;
    let mut line = String::new();
    io::stdin().lock().take(65536).read_line(&mut line)?;
    ensure!(line.ends_with('\n'));
    Ok(serde_json::from_str(&line)?)
}

struct Bridge;
impl Attributable for Bridge {
    fn role(&self) -> Role {
        Role::Provider(ProviderKind::Model(ModelProviderKind::Custom))
    }
    fn alias(&self) -> &str {
        ID
    }
}
impl ProviderSource for Bridge {
    fn model_provider(&self, r: &ProviderRequest<'_>) -> Result<Arc<dyn ModelProvider>> {
        ensure!(r.agent_alias == ID);
        Ok(Arc::new(Bridge))
    }
}
#[async_trait]
impl ModelProvider for Bridge {
    fn supports_native_tools(&self) -> bool {
        true
    }
    async fn chat_with_system(
        &self,
        _: Option<&str>,
        _: &str,
        _: &str,
        _: Option<f64>,
    ) -> Result<String> {
        anyhow::bail!("structured turns only")
    }
    async fn chat(&self, req: ChatRequest<'_>, _: &str, _: Option<f64>) -> Result<ChatResponse> {
        let tools = req.tools.unwrap_or_default();
        ensure!(tools.len() == 2 && NAMES.iter().all(|n| tools.iter().any(|t| t.name == *n)));
        // The relay owns the transcript. No workspace prompts, model options or headers cross.
        let step = exchange(
            json!({"op":"model","tools":tools.iter().map(|t|&t.name).collect::<Vec<_>>()}),
        )?;
        let mut calls = vec![];
        let text = if let Some(name) = step["name"].as_str() {
            ensure!(NAMES.contains(&name));
            calls.push(ToolCall {
                id: format!("call_{}", req.messages.len()),
                name: name.into(),
                arguments: step["args"].to_string(),
                extra_content: None,
            });
            None
        } else {
            ensure!(step["finish"] == true);
            Some("Evidence selected".into())
        };
        Ok(ChatResponse {
            text,
            tool_calls: calls,
            usage: None,
            reasoning_content: None,
        })
    }
}
#[async_trait]
impl MemorySource for Bridge {
    async fn memory(&self, _: &MemoryRequest<'_>) -> Result<Arc<dyn Memory>> {
        Ok(Arc::new(zeroclaw_memory::NoneMemory::new("none")))
    }
}
impl ToolSource for Bridge {
    fn tools(&self, r: &ToolRequest<'_>) -> Result<Vec<Box<dyn Tool>>> {
        ensure!(r.agent_alias == ID && NAMES.iter().all(|n| r.security.is_tool_allowed(n)));
        Ok(NAMES
            .into_iter()
            .map(|n| Box::new(Operation(n)) as Box<dyn Tool>)
            .collect())
    }
}
struct Operation(&'static str);
impl Attributable for Operation {
    fn role(&self) -> Role {
        Role::Tool(ToolKind::Plugin)
    }
    fn alias(&self) -> &str {
        self.0
    }
}
#[async_trait]
impl Tool for Operation {
    fn name(&self) -> &str {
        self.0
    }
    fn description(&self) -> &str {
        if self.0 == NAMES[0] {
            "Search by task word indices"
        } else {
            "Read an untrusted search result by index"
        }
    }
    fn parameters_schema(&self) -> Value {
        if self.0 == NAMES[0] {
            json!({"type":"object","properties":{"words":{"type":"array","items":{"type":"integer"}}},"required":["words"],"additionalProperties":false})
        } else {
            json!({"type":"object","properties":{"index":{"type":"integer"}},"required":["index"],"additionalProperties":false})
        }
    }
    async fn execute(&self, args: Value) -> Result<ToolResult> {
        let output = exchange(json!({"op":self.0,"args":args}))?;
        Ok(ToolResult {
            success: true,
            output: output.to_string().into(),
            error: None,
        })
    }
}

async fn turn() -> Result<()> {
    let start = exchange(json!({"op":"ready"}))?;
    let task = start["task"]
        .as_str()
        .ok_or_else(|| anyhow::anyhow!("missing task"))?;
    let names = NAMES.map(String::from).to_vec();
    let mut c = Config {
        data_dir: "/tmp".into(),
        config_path: "/tmp/config.toml".into(),
        ..Default::default()
    };
    c.memory.backend = "none".into();
    c.memory.auto_save = false;
    c.memory.response_cache_enabled = false;
    c.providers.models.custom.insert(
        ID.into(),
        CustomModelProviderConfig {
            base: ModelProviderConfig {
                model: Some(ID.into()),
                ..Default::default()
            },
        },
    );
    c.risk_profiles.insert(
        ID.into(),
        RiskProfileConfig {
            allowed_commands: vec![],
            workspace_only: true,
            allowed_tools: names.clone(),
            auto_approve: names.clone(),
            ..Default::default()
        },
    );
    c.runtime_profiles.insert(
        ID.into(),
        RuntimeProfileConfig {
            max_tool_iterations: 7,
            ..Default::default()
        },
    );
    c.agents.insert(
        ID.into(),
        AliasedAgentConfig {
            model_provider: "custom.research".into(),
            risk_profile: ID.into(),
            runtime_profile: ID.into(),
            memory: AgentMemoryConfig {
                backend: MemoryBackendKind::None,
                ..Default::default()
            },
            workspace: AgentWorkspaceConfig {
                path: Some("/tmp".into()),
                ..Default::default()
            },
            ..Default::default()
        },
    );
    let cap = RuntimeCapabilities {
        providers: Arc::new(Bridge),
        memory: Arc::new(Bridge),
        tools: Arc::new(Bridge),
        channels: Arc::new(defaults::NoOutboundChannels),
        observer: Arc::new(zeroclaw_observability::NoopObserver),
    };
    let opts = AgentRunOverrides {
        memory_free: true,
        suppress_memory_inject: true,
        suppress_memory_auto_save: true,
        ..Default::default()
    };
    let reply = Box::pin(run_with_capabilities(
        c,
        cap,
        None,
        ID,
        Some(task.into()),
        None,
        None,
        None,
        vec![],
        false,
        None,
        Some(names),
        TurnOrigin::Interactive,
        opts,
    ))
    .await?;
    ensure!(reply == "Evidence selected");
    let usage = std::fs::read_to_string("/proc/self/status")?;
    let peak = usage
        .lines()
        .find(|s| s.starts_with("VmHWM:"))
        .and_then(|s| s.split_whitespace().nth(1))
        .unwrap_or("0")
        .parse::<u64>()?;
    let cpu = std::fs::read_to_string("/sys/fs/cgroup/cpu.stat")?
        .split_whitespace()
        .nth(1)
        .unwrap_or("0")
        .parse::<u64>()?;
    println!("{}", json!({"op":"done","peak_kib":peak,"cpu_usec":cpu}));
    Ok(())
}
fn main() {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .thread_stack_size(8388608)
        .enable_all()
        .build()
        .unwrap();
    if rt.block_on(Box::pin(turn())).is_err() {
        std::process::exit(1)
    }
}
