// Build as an additional binary target of zeroclaw-kernel in a disposable checkout.
use anyhow::{Result, ensure};
use async_trait::async_trait;
use serde_json::{Value, json};
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use zeroclaw_api::{
    attribution::{Attributable, ModelProviderKind, ProviderKind, Role, ToolKind},
    memory_traits::{Memory, MemoryCategory},
    model_provider::{ChatRequest, ChatResponse, ModelProvider, ToolCall},
    tool::{Tool, ToolResult},
};
use zeroclaw_config::{
    multi_agent::{AgentMemoryConfig, AgentWorkspaceConfig, MemoryBackendKind},
    policy::SecurityPolicy,
    schema::{
        AliasedAgentConfig, Config, CustomModelProviderConfig, ModelProviderConfig,
        RiskProfileConfig, RuntimeProfileConfig,
    },
};
use zeroclaw_kernel::{
    agent::execution_tree_budget::{ExecutionTreeBudget, ExecutionTreeReservation},
    composition::{
        MemoryRequest, MemorySource, ProviderRequest, ProviderSource, RuntimeCapabilities,
        ToolRequest, ToolSource, defaults,
    },
    subagent::{SubAgentOverrides, SubAgentSpawn},
    tools::spawn_subagent::SpawnSubagentTool,
};
use zeroclaw_memory::{AgentScopedMemory, NoneMemory, SqliteMemory};

const ALIAS: &str = "dr01";
const READ: &str = "read_result";
const EVIDENCE: &str = "synthetic evidence 17";
const FIRST: &str = "synthetic turn marker alpha";
const SECOND: &str = "synthetic turn marker beta";
const DISALLOWED: [&str; 5] = [
    "shell",
    "file_read",
    "file_write",
    "memory_recall",
    "spawn_subagent",
];

struct Fixture {
    workspace: PathBuf,
    pid: u32,
    memory: Arc<NoneMemory>,
    requests: Arc<AtomicUsize>,
    registries: AtomicUsize,
    reads: Arc<AtomicUsize>,
}

struct Scripted {
    requests: Arc<AtomicUsize>,
}

impl Attributable for Scripted {
    fn role(&self) -> Role {
        Role::Provider(ProviderKind::Model(ModelProviderKind::Custom))
    }

    fn alias(&self) -> &str {
        ALIAS
    }
}

fn action(name: &str, round: usize, args: Value) -> ChatResponse {
    ChatResponse {
        text: None,
        tool_calls: vec![ToolCall {
            id: format!("fixture_{round}"),
            name: name.into(),
            arguments: args.to_string(),
            extra_content: None,
        }],
        usage: None,
        reasoning_content: None,
    }
}

fn answer() -> ChatResponse {
    ChatResponse {
        text: Some("fixture done".into()),
        tool_calls: Vec::new(),
        usage: None,
        reasoning_content: None,
    }
}

#[async_trait]
impl ModelProvider for Scripted {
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
        let tools: Vec<&str> = req
            .tools
            .unwrap_or_default()
            .iter()
            .map(|t| t.name.as_str())
            .collect();
        ensure!(tools == [READ], "unexpected catalog: {tools:?}");
        let round = self.requests.fetch_add(1, Ordering::SeqCst);
        let contains = |role: &str, text: &str| {
            req.messages
                .iter()
                .any(|message| message.role == role && message.content.contains(text))
        };
        if round == DISALLOWED.len() + 2 {
            ensure!(contains("user", SECOND));
            ensure!(
                !req.messages
                    .iter()
                    .any(|m| m.content.contains(FIRST) || m.content.contains(EVIDENCE))
            );
            return Ok(answer());
        }
        ensure!(contains("user", FIRST), "unexpected task in round {round}");
        if round == 0 {
            return Ok(action(READ, round, json!({"index": 0})));
        }
        ensure!(
            contains("tool", EVIDENCE),
            "read_result did not reach provider"
        );
        if round >= 2 {
            let previous = DISALLOWED[round - 2];
            ensure!(
                contains("tool", &format!("Unknown tool: {previous}")),
                "expected rejection of {previous}"
            );
            println!("child refused {previous}");
        }
        Ok(match DISALLOWED.get(round - 1) {
            Some(name) => action(name, round, json!({})),
            None => answer(),
        })
    }
}

impl ProviderSource for Fixture {
    fn model_provider(&self, request: &ProviderRequest<'_>) -> Result<Arc<dyn ModelProvider>> {
        ensure!(request.agent_alias == ALIAS);
        Ok(Arc::new(Scripted {
            requests: Arc::clone(&self.requests),
        }))
    }
}

#[async_trait]
impl MemorySource for Fixture {
    async fn memory(&self, request: &MemoryRequest<'_>) -> Result<Arc<dyn Memory>> {
        ensure!(request.agent_alias == ALIAS);
        Ok(self.memory.clone())
    }
}

struct ReadResult(Arc<AtomicUsize>);

impl Attributable for ReadResult {
    fn role(&self) -> Role {
        Role::Tool(ToolKind::Plugin)
    }

    fn alias(&self) -> &str {
        READ
    }
}

#[async_trait]
impl Tool for ReadResult {
    fn name(&self) -> &str {
        READ
    }

    fn description(&self) -> &str {
        "Read one synthetic document by index"
    }

    fn parameters_schema(&self) -> Value {
        json!({"type": "object", "properties": {"index": {"type": "integer"}}, "required": ["index"], "additionalProperties": false})
    }

    async fn execute(&self, args: Value) -> Result<ToolResult> {
        ensure!(args == json!({"index": 0}));
        self.0.fetch_add(1, Ordering::SeqCst);
        Ok(ToolResult {
            success: true,
            output: EVIDENCE.into(),
            error: None,
        })
    }
}

impl ToolSource for Fixture {
    fn tools(&self, request: &ToolRequest<'_>) -> Result<Vec<Box<dyn Tool>>> {
        ensure!(request.agent_alias == ALIAS);
        ensure!(request.security.workspace_dir.canonicalize()? == self.workspace);
        ensure!(std::process::id() == self.pid, "spawn changed OS process");
        ensure!(request.memory.name() == "none");
        self.registries.fetch_add(1, Ordering::SeqCst);
        Ok(vec![Box::new(ReadResult(Arc::clone(&self.reads)))])
    }
}

fn config(root: &Path) -> Config {
    let mut config = Config {
        data_dir: root.join("data"),
        config_path: root.join("config.toml"),
        ..Config::default()
    };
    config.memory.backend = "none".into();
    config.memory.auto_save = false;
    config.memory.response_cache_enabled = false;
    config.providers.models.custom.insert(
        ALIAS.into(),
        CustomModelProviderConfig {
            base: ModelProviderConfig {
                model: Some(ALIAS.into()),
                ..Default::default()
            },
        },
    );
    let names = [READ.to_string(), SpawnSubagentTool::NAME.to_string()].to_vec();
    config.risk_profiles.insert(
        ALIAS.into(),
        RiskProfileConfig {
            allowed_commands: vec![],
            workspace_only: true,
            allowed_tools: names.clone(),
            auto_approve: names,
            ..Default::default()
        },
    );
    config.runtime_profiles.insert(
        ALIAS.into(),
        RuntimeProfileConfig {
            max_tool_iterations: 10,
            agentic: true,
            ..Default::default()
        },
    );
    config.agents.insert(
        ALIAS.into(),
        AliasedAgentConfig {
            model_provider: "custom.dr01".into(),
            risk_profile: ALIAS.into(),
            runtime_profile: ALIAS.into(),
            memory: AgentMemoryConfig {
                backend: MemoryBackendKind::None,
                ..Default::default()
            },
            workspace: AgentWorkspaceConfig {
                path: Some(root.join("workspace")),
                ..Default::default()
            },
            ..Default::default()
        },
    );
    config
}

async fn check_memory(root: &Path, memory: &NoneMemory) -> Result<()> {
    memory
        .store("fixture", FIRST, MemoryCategory::Core, None)
        .await?;
    ensure!(memory.count().await? == 0);
    ensure!(memory.get("fixture").await?.is_none());
    ensure!(memory.recall(FIRST, 4, None, None, None).await?.is_empty());
    println!("NoneMemory: store succeeded, get/recall/count empty");

    let db = Arc::new(SqliteMemory::new("fixture", &root.join("sqlite"))?);
    let alpha = db.ensure_agent_uuid("alpha").await?;
    let beta = db.ensure_agent_uuid("beta").await?;
    let own = AgentScopedMemory::new(db.clone(), alpha, []);
    let sibling = AgentScopedMemory::new(db.clone(), beta, []);
    own.store(
        "visible",
        "fixture row alpha",
        MemoryCategory::Core,
        Some("task-a"),
    )
    .await?;
    sibling
        .store(
            "private",
            "fixture row beta",
            MemoryCategory::Core,
            Some("task-b"),
        )
        .await?;
    ensure!(db.count().await? == 2);
    ensure!(own.get("visible").await?.is_some());
    ensure!(own.get("private").await?.is_none());
    ensure!(
        own.recall("fixture row beta", 8, None, None, None)
            .await?
            .iter()
            .all(|row| row.key != "private")
    );
    ensure!(own.forget("private").await.is_err());
    ensure!(own.purge_session("task-a").await? == 1);
    ensure!(own.get("visible").await?.is_none());
    ensure!(sibling.get("private").await?.is_some());
    println!(
        "SQLite + AgentScopedMemory: own row readable, sibling read/delete denied, own session logically purged"
    );
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let temporary = tempfile::tempdir()?;
    let root = temporary.path().canonicalize()?;
    let config = Arc::new(config(&root));
    let workspace = root.join("workspace");
    std::fs::create_dir(&workspace)?;
    let policy = Arc::new(SecurityPolicy::for_agent(&config, ALIAS)?);
    let fixture = Arc::new(Fixture {
        workspace,
        pid: std::process::id(),
        memory: Arc::new(NoneMemory::new(ALIAS)),
        requests: Arc::new(AtomicUsize::new(0)),
        registries: AtomicUsize::new(0),
        reads: Arc::new(AtomicUsize::new(0)),
    });
    let capabilities = RuntimeCapabilities {
        providers: fixture.clone(),
        memory: fixture.clone(),
        tools: fixture.clone(),
        channels: Arc::new(defaults::NoOutboundChannels),
        observer: Arc::new(zeroclaw_observability::NoopObserver),
    };
    let child = SpawnSubagentTool::new(config.clone(), ALIAS, policy.clone())
        .with_capabilities(capabilities, None);
    let builder = || SubAgentSpawn::for_agent_with_policy(&config, ALIAS, policy.clone());
    let mut wider = (*policy).clone();
    wider.workspace_dir = root.join("other-workspace");
    ensure!(
        builder()?
            .build(SubAgentOverrides {
                policy: Some(wider),
                ..Default::default()
            })
            .is_err()
    );
    ensure!(
        builder()?
            .build(SubAgentOverrides {
                allowed_agent_aliases: Some(HashSet::from(["other".into()])),
                ..Default::default()
            })
            .is_err()
    );
    println!("SubAgentSpawn: outside workspace and sibling memory allowlist denied");

    for prompt in [FIRST, SECOND] {
        let result = child.execute(json!({"prompt": prompt})).await?;
        ensure!(
            result.success && result.output.contains("fixture done"),
            "{:?}",
            result.error
        );
    }
    ensure!(fixture.requests.load(Ordering::SeqCst) == DISALLOWED.len() + 3);
    ensure!(fixture.registries.load(Ordering::SeqCst) == 2);
    ensure!(fixture.reads.load(Ordering::SeqCst) == 1);
    println!(
        "spawn_subagent: child catalog read_result only, child policy workspace equals parent's, same PID, fresh prompt"
    );

    check_memory(&root, &fixture.memory).await?;
    let budget = ExecutionTreeBudget::root(2);
    ensure!(budget.child().reserve()? == ExecutionTreeReservation::Iteration);
    ensure!(budget.child().reserve().is_err());
    ensure!(budget.reserve()? == ExecutionTreeReservation::FinalCompletion);
    ensure!(budget.remaining() == 0);
    println!("ExecutionTreeBudget: child consumed one slot, final slot reserved for root");

    temporary.close()?;
    ensure!(!root.exists());
    println!("temporary workspace removed");
    Ok(())
}
