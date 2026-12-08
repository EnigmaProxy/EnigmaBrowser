//! Runs the bundled `enigmabrowser` CLI.
//!
//! * Fast commands go to one persistent `enigmabrowser rpc` process (JSON lines).
//! * `mode: process` commands run in their own short-lived process.
//! * Profile launches are long-running processes; their output is drained so the
//!   CLI never blocks or fails on a closed pipe.
//!
//! The CLI is the only component that touches profiles, proxies, the credential
//! store or the network; this layer just moves validated argv and results.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command as Process, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use serde_json::{json, Value};

use crate::commands::{Command, Invocation, Mode, Output};

const LAUNCH_TIMEOUT: Duration = Duration::from_secs(120);

pub struct Backend {
    cli: PathBuf,
    rpc: Mutex<Option<Rpc>>,
    next_id: AtomicU64,
}

struct Rpc {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

struct Reply {
    code: i32,
    stdout: String,
    stderr: String,
}

fn command(cli: &PathBuf) -> Process {
    #[cfg_attr(not(windows), allow(unused_mut))] // only changed on Windows
    let mut cmd = Process::new(cli);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

impl Backend {
    pub fn new(cli: PathBuf) -> Self {
        Self { cli, rpc: Mutex::new(None), next_id: AtomicU64::new(1) }
    }

    /// Run a validated command and convert its output.
    pub fn run(&self, spec: &Command, inv: Invocation) -> Result<Value, String> {
        let reply = match spec.mode {
            Mode::Rpc => self.call_rpc(&inv)?,
            Mode::Process => self.call_process(&inv)?,
        };
        if reply.code != 0 && !spec.allow_nonzero.contains(&reply.code) {
            let text = if reply.stderr.trim().is_empty() { &reply.stdout } else { &reply.stderr };
            let message = text.trim().trim_start_matches("error: ").to_owned();
            return Err(if message.is_empty() { format!("command failed with code {}", reply.code) } else { message });
        }
        match spec.output {
            Output::Json if reply.stdout.trim().is_empty() => Ok(Value::Null),
            Output::Json => serde_json::from_str(&reply.stdout).map_err(|e| format!("unexpected CLI output: {e}")),
            Output::Text => Ok(Value::String(reply.stdout.trim().to_owned())),
        }
    }

    fn spawn_rpc(&self) -> Result<Rpc, String> {
        let mut child = command(&self.cli)
            .arg("rpc")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("cannot start the EnigmaBrowser CLI ({}): {e}", self.cli.display()))?;
        let stdin = child.stdin.take().ok_or("CLI stdin unavailable")?;
        let stdout = BufReader::new(child.stdout.take().ok_or("CLI stdout unavailable")?);
        Ok(Rpc { child, stdin, stdout })
    }

    fn call_rpc(&self, inv: &Invocation) -> Result<Reply, String> {
        let mut guard = self.rpc.lock().map_err(|_| "backend state poisoned")?;
        // (Re)start the sidecar if it is not running.
        let alive = match guard.as_mut() {
            Some(rpc) => matches!(rpc.child.try_wait(), Ok(None)),
            None => false,
        };
        if !alive {
            *guard = Some(self.spawn_rpc()?);
        }
        let rpc = guard.as_mut().expect("rpc started above");
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let request = json!({ "id": id, "argv": inv.argv, "stdin": inv.stdin });
        let result = (|| -> Result<Reply, String> {
            writeln!(rpc.stdin, "{request}").map_err(|e| format!("CLI sidecar write failed: {e}"))?;
            rpc.stdin.flush().map_err(|e| format!("CLI sidecar write failed: {e}"))?;
            let mut line = String::new();
            if rpc.stdout.read_line(&mut line).map_err(|e| format!("CLI sidecar read failed: {e}"))? == 0 {
                return Err("CLI sidecar exited unexpectedly".into());
            }
            let msg: Value = serde_json::from_str(&line).map_err(|e| format!("malformed sidecar reply: {e}"))?;
            if msg["id"].as_u64() != Some(id) {
                return Err("sidecar reply out of order".into());
            }
            Ok(Reply {
                code: msg["code"].as_i64().unwrap_or(1) as i32,
                stdout: msg["stdout"].as_str().unwrap_or_default().to_owned(),
                stderr: msg["stderr"].as_str().unwrap_or_default().to_owned(),
            })
        })();
        if result.is_err() {
            // Drop a sidecar in an unknown state; the next call starts a fresh one.
            if let Some(mut rpc) = guard.take() {
                let _ = rpc.child.kill();
                let _ = rpc.child.wait();
            }
        }
        result
    }

    fn call_process(&self, inv: &Invocation) -> Result<Reply, String> {
        let mut child = command(&self.cli)
            .args(&inv.argv)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("cannot start the EnigmaBrowser CLI ({}): {e}", self.cli.display()))?;
        if let Some(mut stdin) = child.stdin.take() {
            stdin.write_all(inv.stdin.as_deref().unwrap_or_default().as_bytes()).map_err(|e| format!("CLI write failed: {e}"))?;
        }
        let output = child.wait_with_output().map_err(|e| format!("CLI failed: {e}"))?;
        Ok(Reply {
            code: output.status.code().unwrap_or(1),
            stdout: String::from_utf8_lossy(&output.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&output.stderr).into_owned(),
        })
    }

    /// Start a long-running CLI process (a profile launch) and wait until it reports
    /// that the browser is running. The process outlives this call.
    pub fn spawn(&self, inv: Invocation) -> Result<Value, String> {
        let mut child = command(&self.cli)
            .args(&inv.argv)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("cannot start the EnigmaBrowser CLI ({}): {e}", self.cli.display()))?;
        let pid = child.id();
        let stdout = child.stdout.take().ok_or("CLI stdout unavailable")?;
        let mut stderr = child.stderr.take().ok_or("CLI stderr unavailable")?;
        let (tx, rx) = mpsc::channel::<Result<(), String>>();

        let stderr_text = std::sync::Arc::new(Mutex::new(String::new()));
        let stderr_sink = stderr_text.clone();
        thread::spawn(move || {
            let mut buf = [0u8; 4096];
            while let Ok(n) = stderr.read(&mut buf) {
                if n == 0 {
                    break;
                }
                if let Ok(mut s) = stderr_sink.lock() {
                    if s.len() < 64 * 1024 {
                        s.push_str(&String::from_utf8_lossy(&buf[..n]));
                    }
                }
            }
        });
        thread::spawn(move || {
            let mut ready = false;
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                if !ready && line.starts_with("Browser running") {
                    ready = true;
                    let _ = tx.send(Ok(()));
                }
            }
            // stdout closed: the CLI exited. Reap it so no zombie remains.
            let status = child.wait();
            if !ready {
                let code = status.ok().and_then(|s| s.code()).unwrap_or(1);
                let _ = tx.send(Err(format!("launch exited with code {code}")));
            }
        });

        match rx.recv_timeout(LAUNCH_TIMEOUT) {
            Ok(Ok(())) => Ok(json!({ "pid": pid })),
            Ok(Err(fallback)) => {
                // Give the stderr reader a moment to collect the CLI's error message.
                thread::sleep(Duration::from_millis(100));
                let text = stderr_text.lock().map(|s| s.trim().to_owned()).unwrap_or_default();
                Err(if text.is_empty() { fallback } else { text.trim_start_matches("error: ").to_owned() })
            }
            Err(_) => Err("the browser did not start within 120 seconds".into()),
        }
    }

    /// Stop the rpc sidecar (on application exit). Launched browsers keep running
    /// as independent sessions and can be stopped later from the app or the CLI.
    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.rpc.lock() {
            if let Some(mut rpc) = guard.take() {
                drop(rpc.stdin); // EOF ends the rpc loop cleanly
                for _ in 0..20 {
                    if matches!(rpc.child.try_wait(), Ok(Some(_))) {
                        return;
                    }
                    thread::sleep(Duration::from_millis(50));
                }
                let _ = rpc.child.kill();
                let _ = rpc.child.wait();
            }
        }
    }
}
