# -*- coding: utf-8 -*-
"""
Şarkıların Anlamı (@songtraibot) — GitHub Depo & Saatlik Actions Otomasyon Kurucu
=================================================================================
`gh.exe` üzerinden `thezencirs/songtrai-bot` deposunu oluşturur/günceller,
tüm kaynak kodları, yetenekleri (`skills/`) ve `.github/workflows/songtrai_hourly_pipeline.yml`
iş akışını yükler ve `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` secret'larını tanımlar.
"""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent
GH_EXE = r"C:\Users\zenci\.gemini\antigravity\scratch\tools\gh\bin\gh.exe"
REPO_SLUG = "thezencirs/songtrai-bot"
BOT_TOKEN = "8824304361:AAFeGn-3yjGbd_YA-80GHo3wS6p2v-b-pRA"
ADMIN_CHAT_ID = "995164733"


def _run_gh(args: list, input_bytes: Optional[bytes] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [GH_EXE] + args,
        input=input_bytes,
        capture_output=True,
    )


def ensure_repo_exists() -> None:
    chk = _run_gh(["api", f"repos/{REPO_SLUG}"])
    if chk.returncode != 0:
        print(f"📦 [{REPO_SLUG}] GitHub deposu oluşturuluyor...")
        _run_gh([
            "repo",
            "create",
            REPO_SLUG,
            "--public",
            "--description",
            "Şarkıların Anlamı (@songtraibot) — 10 Dil Popüler Şarkı & 2K Saf Beyaz Stüdyo GraphMotion Reels Otomasyonu",
        ])
    else:
        print(f"✅ [{REPO_SLUG}] GitHub deposu mevcut.")


def put_file_to_github(rel_path: str, abs_path: Path) -> bool:
    content_b64 = base64.b64encode(abs_path.read_bytes()).decode("ascii")
    sha = None
    get_p = _run_gh(["api", f"repos/{REPO_SLUG}/contents/{rel_path}"])
    if get_p.returncode == 0:
        try:
            sha = json.loads(get_p.stdout.decode("utf-8")).get("sha")
        except Exception:
            pass

    payload = {
        "message": f"feat(songtraibot): sync {rel_path}",
        "content": content_b64,
        "branch": "main",
    }
    if sha:
        payload["sha"] = sha

    put_p = _run_gh(
        ["api", "--method", "PUT", f"repos/{REPO_SLUG}/contents/{rel_path}", "--input", "-"],
        input_bytes=json.dumps(payload).encode("utf-8"),
    )
    ok = put_p.returncode == 0
    print(f"  {'✅' if ok else '⚠️'} {rel_path}")
    return ok


def deploy_all() -> None:
    ensure_repo_exists()

    files_to_sync = [
        "GEMINI.md",
        "README.md",
        "requirements.txt",
        "run_songtrai_pipeline.ps1",
        "src/agent_team_registry.py",
        "src/qa_translation_guardian.py",
        "src/song_catalog_10langs.py",
        "src/white_studio_optics.py",
        "src/era_audio_decks.py",
        "src/audio_karaoke_sync_engine.py",
        "src/studio_vinyl_audio_engine.py",
        "src/render_songtrai_reels.py",
        "src/telegram_songtrai_ingestor.py",
        "src/telegram_songtrai_publisher.py",
        "src/youtube_songtrai_automator.py",
        "src/main.py",
        ".github/workflows/songtrai_hourly_pipeline.yml",
        "skills/songtrai-white-studio-lyric-graphmotion/SKILL.md",
        "skills/songtrai-multiagent-autonomous-holding/SKILL.md",
    ]
    if (BASE_DIR / "output" / "zero_repeat_ledger.json").exists():
        files_to_sync.append("output/zero_repeat_ledger.json")

    for rel in files_to_sync:
        abs_p = BASE_DIR / rel
        if abs_p.exists():
            put_file_to_github(rel, abs_p)

    # GitHub Actions Secrets tanımla
    _run_gh(["secret", "set", "TELEGRAM_BOT_TOKEN", "--repo", REPO_SLUG, "--body", BOT_TOKEN])
    _run_gh(["secret", "set", "TELEGRAM_CHAT_ID", "--repo", REPO_SLUG, "--body", ADMIN_CHAT_ID])
    print("🔐 [GitHub Secrets]: TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID kaydedildi.")


if __name__ == "__main__":
    deploy_all()
