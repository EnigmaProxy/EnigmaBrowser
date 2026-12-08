fn main() {
    // Declare the app's own IPC commands so they must be explicitly granted in
    // capabilities/default.json (deny-by-default for any other window or origin).
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["run_command", "spawn_command"])),
    )
    .expect("failed to run tauri-build");
}
