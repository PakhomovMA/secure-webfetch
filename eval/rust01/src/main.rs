//! Offline MCP experiment. Only the operator's fixed research UDS is reachable.
use rmcp::{
    RoleServer, ServerHandler, ServiceExt,
    model::*,
    service::RequestContext,
    transport::{Transport, async_rw::AsyncRwTransport},
};
use serde::Deserialize;
use serde_json::json;
use std::{borrow::Cow, collections::HashSet, io, path::PathBuf, sync::LazyLock, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, Stdin, Stdout},
    net::UnixStream,
    sync::watch,
    time::timeout,
};
use uuid::Uuid;
mod validation;

#[derive(Deserialize)]
struct Contract {
    tool: Tool,
    messages: std::collections::HashMap<String, String>,
}
static CONTRACT: LazyLock<Contract> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../contract.json")).expect("embedded contract")
});

fn failure(code: &str) -> CallToolResult {
    CallToolResult::structured_error(json!({"status":"error","request_id":Uuid::new_v4(),
        "code":code,"message":CONTRACT.messages[code]}))
}

struct Research {
    socket: PathBuf,
    eof: watch::Receiver<bool>,
}
impl Research {
    async fn call(&self, task: validation::Task) -> io::Result<CallToolResult> {
        let mut socket =
            match timeout(Duration::from_secs(5), UnixStream::connect(&self.socket)).await? {
                Ok(socket) => socket,
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::NotFound | io::ErrorKind::ConnectionRefused
                    ) =>
                {
                    return Ok(failure("BROKER_OFFLINE"));
                }
                Err(e) => return Err(e),
            };
        let mut data = serde_json::to_vec(&task)?;
        data.push(b'\n');
        socket.write_all(&data).await?;
        let mut line = Vec::new();
        BufReader::new(socket.take(65537))
            .read_until(b'\n', &mut line)
            .await?;
        if line.pop() != Some(b'\n') {
            return Err(io::ErrorKind::InvalidData.into());
        }
        validation::reply(&line).ok_or_else(|| io::ErrorKind::InvalidData.into())
    }
}

impl ServerHandler for Research {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().build())
            .with_protocol_version(ProtocolVersion::V_2025_11_25)
            .with_server_info(Implementation::new("Research", "0.1.0"))
    }

    fn supported_protocol_versions(&self) -> Cow<'static, [ProtocolVersion]> {
        Cow::Owned(vec![ProtocolVersion::V_2025_11_25])
    }

    async fn list_tools(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, ErrorData> {
        Ok(ListToolsResult::with_all_items(vec![CONTRACT.tool.clone()]))
    }

    async fn call_tool(
        &self,
        request: CallToolRequestParams,
        context: RequestContext<RoleServer>,
    ) -> Result<CallToolResponse, ErrorData> {
        let Some(task) = validation::task(request) else {
            return Ok(failure("INVALID_TASK").into());
        };
        let mut eof = self.eof.clone();
        let result = tokio::select! {
            biased;
            _ = context.ct.cancelled() => return Err(cancelled()),
            _ = eof.wait_for(|closed| *closed) => return Err(cancelled()),
            result = timeout(Duration::from_secs(100), self.call(task)) => match result{
                Ok(Ok(reply))=>reply,
                _=>failure("UNAVAILABLE"),
            },
        };
        Ok(result.into())
    }
}
fn cancelled() -> ErrorData {
    ErrorData::new(ErrorCode(0), "Request cancelled", None)
}

// rmcp suppresses replies to cancelled legacy requests. The existing MCP emits
// one JSON-RPC error with code 0. Only acknowledge pending tool calls, once.
struct Legacy {
    stdio: AsyncRwTransport<RoleServer, Stdin, Stdout>,
    pending: HashSet<RequestId>,
    eof: watch::Sender<bool>,
}
impl Transport<RoleServer> for Legacy {
    type Error = io::Error;

    fn send(
        &mut self,
        message: ServerJsonRpcMessage,
    ) -> impl Future<Output = io::Result<()>> + Send + 'static {
        match &message {
            JsonRpcMessage::Response(r) => {
                self.pending.remove(&r.id);
            }
            JsonRpcMessage::Error(e) => {
                if let Some(id) = &e.id {
                    self.pending.remove(id);
                }
            }
            _ => (),
        }
        self.stdio.send(message)
    }
    async fn receive(&mut self) -> Option<ClientJsonRpcMessage> {
        let message = self.stdio.receive().await;
        match &message {
            None => {
                self.eof.send_replace(true);
            }
            Some(JsonRpcMessage::Request(req))
                if matches!(req.request, ClientRequest::CallToolRequest(_)) =>
            {
                self.pending.insert(req.id.clone());
            }
            Some(JsonRpcMessage::Notification(notif)) => {
                if let ClientNotification::CancelledNotification(c) = &notif.notification
                    && let Some(id) = &c.params.request_id
                    && self.pending.remove(id)
                {
                    tokio::spawn(
                        self.stdio
                            .send(JsonRpcMessage::error(cancelled(), Some(id.clone()))),
                    );
                }
            }
            _ => (),
        }
        message
    }
    async fn close(&mut self) -> io::Result<()> {
        self.stdio.close().await
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let Some(directory) = std::env::var_os("DMZ_CONFIG_DIR") else {
        std::process::exit(2)
    };
    let (eof, rx) = watch::channel(false);
    let server = Research {
        socket: PathBuf::from(directory).join("research.sock"),
        eof: rx,
    };
    let (input, output) = rmcp::transport::stdio();
    let transport = Legacy {
        stdio: AsyncRwTransport::new(input, output).with_max_line_length(65536),
        pending: HashSet::new(),
        eof,
    };
    if let Ok(running) = server.serve(transport).await {
        let _ = running.waiting().await;
    }
}
