"""Exercise the Mac checkout, including real dependencies, with no user profile or platform login."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile


def smoke(sandbox):
    sandbox.mkdir(exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    workspace = sandbox / "工作区 with spaces"
    skills = sandbox / "skills"
    link = skills / "cy-charmyee"
    entry = root / "scripts/invoke.sh"
    env = dict(os.environ, CY_UPDATE_CHECK="0", CY_LEXICON_OFFLINE="1")
    for key in ("CY_WORKSPACE", "DYB_WORKSPACE"):
        env.pop(key, None)
    env["CY_STATE_DIR"] = str(sandbox / "state")
    env["CY_MODEL_DIR"] = str(sandbox / "models")

    def run(*args):
        result = subprocess.run([entry, *args], env=env, cwd=sandbox, stdout=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError(result.stdout.decode()[:600])
        return json.loads(result.stdout)

    setup = run("setup", "--workspace", workspace, "--link", "--skills-root", skills)
    assert link.is_symlink() and link.resolve() == root
    assert Path(setup["workspace"]) == workspace
    entry = link / "scripts/invoke.sh"
    guide = run("guide")
    assert guide["public_skill"] == "cy-charmyee" and len(guide["modules"]) == 6
    assert all(Path(path).is_file() for path in guide["modules"].values())
    doctor = run("doctor")
    assert doctor["status"] == "environment_ready" and doctor["entrypoint"] == setup["entrypoint"]
    assert doctor["runtime_python"] == setup["runtime_python"]
    assert (workspace / "AGENTS.md").read_text().count("scripts/invoke.sh") == 1
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(workspace / ".local/browsers")
    subprocess.run([doctor["runtime_python"], "-c", """
from playwright.sync_api import sync_playwright
with sync_playwright() as driver:
    browser = driver.chromium.launch(headless=True)
    try:
        page = browser.new_page()
        page.set_content("<title>Offline</title>")
        assert page.title() == "Offline"
    finally:
        browser.close()
"""], check=True, env=env)
    source = sandbox / "文稿 ' sample.txt"
    source.write_text("保留我的原文。", encoding="utf-8")
    task = run("plan-text", source)["id"]
    run("confirm", task, "--purpose", "transcribe", "--evidence", "核对本地文稿")
    assert run("run", task)["status"] == "awaiting_review"
    review = workspace / "runs" / task / "review.txt"
    review.write_bytes(source.read_bytes())
    run("register-review", task, "--file", review)
    result = run("deliver", task)
    output = workspace / result["delivery"]["file"]
    assert result["status"] == "completed" and "保留我的原文。" in output.read_text(encoding="utf-8-sig")
    video = sandbox / "片段 ' test.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=s=80x60:d=1",
                    "-f", "lavfi", "-i", "sine=duration=0.5", "-c:v", "mpeg4", video], check=True)
    assert run("direct", video, "--cached-only")["has_audio"]
    clip = run("listen", video, "--emit")
    assert clip["status"] == "audio_ready" and base64.b64decode(clip["audio"]["data"], validate=True)
    assert not clip["transcribed"]
    start = workspace / "开始使用.md"
    start.write_text("保留我的笔记", encoding="utf-8")
    setup_again = run("setup", "--link", "--skills-root", skills)
    assert setup_again["workspace"] == str(workspace) and output.is_file()
    assert start.read_text() == "保留我的笔记"
    assert source.read_text() == "保留我的原文。"
    print("Passed linked checkout, repeat setup, offline Chromium, text delivery and audio handoff.")


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Reuse the same dependencies in the next CI step.
        smoke(Path(os.environ["RUNNER_TEMP"]).resolve() / "cy-mac")
    else:
        with tempfile.TemporaryDirectory(prefix="cy-mac-") as area:
            smoke(Path(area).resolve())
