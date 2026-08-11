import subprocess


def activate_macos_application(bundle_identifier: str) -> bool:
    command = [
        "/usr/bin/osascript",
        "-e",
        f'tell application id "{bundle_identifier}" to activate',
    ]
    if bundle_identifier == "com.github.wez.wezterm":
        command.extend(
            [
                "-e",
                'tell application "System Events" to tell application process '
                '"wezterm-gui" to if exists window "tmux" then tell window '
                '"tmux" to perform action "AXRaise"',
            ]
        )
    try:
        subprocess.run(
            command,
            check=True,
            stderr=subprocess.PIPE,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", None) or str(error)
        raise ValueError(
            f"terminal application could not be activated: {detail}"
        ) from error
    return True
