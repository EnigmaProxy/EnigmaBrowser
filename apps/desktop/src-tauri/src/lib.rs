//! EnigmaBrowser Manager — Tauri core.
//!
//! The webview has exactly two IPC entry points, `run_command` and `spawn_command`.
//! Both accept only a command name from the embedded `commands.json` contract plus
//! typed parameters, which are validated here before the bundled CLI runs.

mod backend;
mod commands;

use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{Map, Value};
use tauri::{Manager, RunEvent, State};

use backend::Backend;
use commands::Spec;

struct AppState {
    spec: Spec,
    backend: Arc<Backend>,
}

#[tauri::command]
async fn run_command(state: State<'_, Arc<AppState>>, name: String, params: Map<String, Value>) -> Result<Value, String> {
    let state = Arc::clone(&state);
    tauri::async_runtime::spawn_blocking(move || {
        let spec = state.spec.commands.get(&name).ok_or_else(|| format!("unknown command {name}"))?;
        let inv = commands::build(spec, &params)?;
        state.backend.run(spec, inv)
    })
    .await
    .map_err(|e| format!("backend task failed: {e}"))?
}

#[tauri::command]
async fn spawn_command(state: State<'_, Arc<AppState>>, name: String, params: Map<String, Value>) -> Result<Value, String> {
    let state = Arc::clone(&state);
    tauri::async_runtime::spawn_blocking(move || {
        let spec = state.spec.spawn.get(&name).ok_or_else(|| format!("unknown command {name}"))?;
        let inv = commands::build(spec, &params)?;
        state.backend.spawn(inv)
    })
    .await
    .map_err(|e| format!("backend task failed: {e}"))?
}

/// Locate the bundled CLI (a PyInstaller one-folder build shipped as a resource).
/// Debug builds may point `ENIGMABROWSER_CLI` at a development install instead.
fn resolve_cli(app: &tauri::App) -> PathBuf {
    if cfg!(debug_assertions) {
        if let Some(path) = std::env::var_os("ENIGMABROWSER_CLI") {
            return PathBuf::from(path);
        }
    }
    let exe = if cfg!(windows) { "enigmabrowser-cli.exe" } else { "enigmabrowser-cli" };
    app.path()
        .resource_dir()
        .map(|dir| dir.join("cli").join(exe))
        .unwrap_or_else(|_| PathBuf::from(exe))
}

/// Restore and focus the main window (used when a second instance is started).
fn focus_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        // Each step is best effort: a failure (e.g. the window is closing) is reported but must not take the app down.
        for (step, result) in [("unminimize", window.unminimize()), ("show", window.show()), ("focus", window.set_focus())] {
            if let Err(err) = result {
                eprintln!("enigmabrowser-manager: could not {step} the main window: {err}");
            }
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        // Must be registered first: a second launch hands over to the running instance and exits before it creates
        // a window, so two Managers never share the WebView2 data folder or run two CLI sidecars on the same data.
        // Arguments of the second launch are ignored; it only brings the existing window to the front.
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| focus_main_window(app)))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let cli = resolve_cli(app);
            app.manage(Arc::new(AppState { spec: commands::load_spec(), backend: Arc::new(Backend::new(cli)) }));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![run_command, spawn_command])
        .build(tauri::generate_context!())
        .expect("error while building EnigmaBrowser Manager");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<Arc<AppState>>() {
                state.backend.shutdown();
            }
        }
    });
}
