# -*- coding: utf-8 -*-
"""
Şarkıların Anlamı (@songtraibot) — Ana Orkestrasyon & Saatlik Stok Üretim Motoru
================================================================================
1) @songtraibot Telegram kuyruğunu kontrol eder (kullanıcının gönderdiği 10 dil komutu veya şarkı adını yakalar).
2) 10 Global Dil (İngilizce, Rusça, Japonca, Almanca, İspanyolca, Korece, Çince, İtalyanca, Fransızca, Hintçe)
   arasından Sıfır-Tekrar Çift Kilit ile popüler şarkıyı ve tertemiz edebi Türkçe çevirisini hazırlar.
3) Saf Beyaz Stüdyo (#FFFFFF) • Sıfır Uzay/AI İzi • Gerçek Plak & 2K QHD+ (1440x2560 @ 30 FPS) GraphMotion
   Reels videosunu üretir.
4) @songtraibot üzerinden:
   - Mesaj 1: 2K MP4 Video + Sosyal Medya Nakarat Saniyesi Eşleştirme Rehberi + 10 Dil Hızlı Üretim Butonları
   - Mesaj 2: %100 Saf Kopyala-Yapıştır Sosyal Medya Açıklaması (Sıfır ekstra başlık)
   olarak teslim eder.
"""

import argparse
import os
import sys
import time
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_team_registry import run_agent_team_pipeline_audit
from audio_karaoke_sync_engine import synchronize_song_karaoke_timeline
from qa_translation_guardian import TranslationQAGateError
from render_songtrai_reels import render_songtrai_graphmotion_reel
from song_catalog_10langs import (
    build_live_song_concept_from_query,
    select_next_song_concept,
)
from telegram_songtrai_ingestor import pop_next_telegram_song_request
from telegram_songtrai_publisher import (
    configure_songtrai_bot_profile,
    deliver_songtrai_package_to_telegram,
    load_target_chat_ids,
    tg_api,
)
from youtube_songtrai_automator import (
    YT_UPLOADED_LEDGER_PATH,
    format_youtube_telegram_control_report,
    mark_youtube_song_uploaded,
    publish_song_to_youtube_gufteai,
    run_gufteai_channel_analytics,
    select_next_youtube_viral_song,
)

DAILY_YOUTUBE_TARGET = 2  # Günlük hedef: Sabah 10:00 (Viral İngilizce) + Akşam 20:00 (Viral Başka Dil)


def _resolve_slot(raw_slot: str) -> str:
    """--slot verilmediyse saate göre otomatik belirler: 15:00 öncesi '10:00', sonrası '20:00'."""
    if raw_slot in ("10:00", "20:00"):
        return raw_slot
    return "10:00" if time.localtime().tm_hour < 15 else "20:00"


def _youtube_daily_guard(slot: str) -> Optional[str]:
    """Bugün bu slot zaten yayınlandıysa veya günlük 2 hedefe ulaşıldıysa çıkış nedenini döndürür."""
    import datetime
    import json as _json

    if not YT_UPLOADED_LEDGER_PATH.exists():
        return None
    try:
        history = _json.loads(YT_UPLOADED_LEDGER_PATH.read_text(encoding="utf-8")).get("history") or []
    except Exception:
        return None
    today = datetime.date.today().isoformat()
    published_today = [
        h for h in history
        if str(h.get("timestamp", "")).startswith(today) and str(h.get("youtube_url", "")).startswith("http")
    ]
    if len(published_today) >= DAILY_YOUTUBE_TARGET:
        return f"Bugünün {DAILY_YOUTUBE_TARGET} paylaşım hedefi tamamlandı ({len(published_today)}/{DAILY_YOUTUBE_TARGET})."
    if any(h.get("slot_trt") == slot for h in published_today):
        return f"{slot} slotu bugün zaten yayınlandı."
    return None


def _acquire_pipeline_lock(out_dir: str, max_age_sec: int = 1200) -> Optional[str]:
    """Aynı anda iki zamanlayıcının (Antigravity + Görev Zamanlayıcı) çakışıp yarım video yüklemesini %100 önler."""
    lock_path = os.path.join(out_dir, "songtrai_pipeline.lock")
    if os.path.exists(lock_path):
        try:
            age = time.time() - os.path.getmtime(lock_path)
            if age < max_age_sec:
                print(f"🔒 [Çift Çalışma Koruması]: Başka bir üretim şu an aktif ({int(age)}sn önce başladı). Çakışmayı önlemek için çıkılıyor.")
                return None
        except Exception:
            pass
    try:
        with open(lock_path, "w", encoding="utf-8") as lf:
            lf.write(str(os.getpid()))
    except Exception:
        pass
    return lock_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", default=os.environ.get("SONGTRAI_LANGUAGE", "otomatik"))
    parser.add_argument("--query", default=os.environ.get("SONGTRAI_QUERY", ""))
    parser.add_argument("--batch-count", type=int, default=int(os.environ.get("SONGTRAI_BATCH_COUNT", "1")))
    parser.add_argument("--output", default="output/songtrai_reel_final.mp4")
    parser.add_argument("--slot", default=os.environ.get("SONGTRAI_SLOT", ""))
    parser.add_argument("--youtube-publish", action="store_true")
    parser.add_argument("--only-if-telegram-pending", action="store_true")
    parser.add_argument("--setup-bot", action="store_true")
    parser.add_argument("--no-telegram-publish", action="store_true")
    args = parser.parse_args()
    args.slot = _resolve_slot(args.slot)

    out_dir = os.path.dirname(args.output) or "output"
    os.makedirs(out_dir, exist_ok=True)

    # Günlük 2 paylaşım sınırı: Gereksiz render/CPU/karbon harcamadan en başta çık
    if args.youtube_publish:
        guard_reason = _youtube_daily_guard(args.slot)
        if guard_reason:
            print(f"✅ [Günlük Hedef Koruması]: {guard_reason} Üretim yapılmadan çıkılıyor.")
            return

    lock_file = _acquire_pipeline_lock(out_dir)
    if lock_file is None:
        return

    try:
        if args.setup_bot:
            cfg = configure_songtrai_bot_profile()
            print(f"🤖 [@songtraibot Profil & 11 Dil Komut Yapılandırması]: {cfg}")

        # YouTube modunda Telegram kullanıcı talepleri YouTube'a basılmaz (kuyruk GitHub tarafında işlenir)
        pending_song = None if args.youtube_publish else pop_next_telegram_song_request()
        if args.only_if_telegram_pending and pending_song is None:
            print("ℹ️ [Hızlı Telegram Kuyruk Kontrolü] @songtraibot üzerinde bekleyen yeni talep yok, adım tamamlandı.")
            return

        batch_n = max(1, min(10, args.batch_count))
        for b_idx in range(batch_n):
            pre_sync = None
            if b_idx == 0 and pending_song is not None:
                song = pending_song
            elif b_idx == 0 and args.query.strip():
                song = build_live_song_concept_from_query(args.query.strip(), forced_lang=args.language)
            elif args.youtube_publish:
                # 0.00sn gerçek vokal senkronu (sync_verified) ve QA çeviri doğrulaması geçmiş mega-hit şarkıyı seç
                use_hook_intro = os.environ.get("SONGTRAI_ENABLE_HOOK_INTRO", "0").strip() == "1"
                sync_target_dur = 24.5 if use_hook_intro else 26.5
                song = select_next_youtube_viral_song(
                    force_language=args.language if b_idx == 0 else "otomatik", slot=args.slot
                )
                candidate_ok = False
                for _try_sync in range(6):
                    try:
                        pre_sync = synchronize_song_karaoke_timeline(song, target_duration=sync_target_dur)
                        if pre_sync.get("sync_verified"):
                            candidate_ok = True
                            break
                        skip_reason = "SKIPPED_UNVERIFIED_SYNC"
                        print(f"⚠️ [Senkron Kalite Barajı]: {song['id']} önizlemesinde tam vokal senkronu bulunamadı, sıradaki şarkıya geçiliyor...")
                    except TranslationQAGateError as qa_err:
                        skip_reason = "SKIPPED_QA_GATE"
                        print(f"{qa_err} -> Sıradaki şarkıya geçiliyor...")
                    mark_youtube_song_uploaded(song, yt_url=skip_reason, slot_label=args.slot)
                    song = select_next_youtube_viral_song(force_language="otomatik", slot=args.slot)
                if not candidate_ok:
                    print("🛑 [KALİTE DEVRE KESİCİ]: Uygun senkron ve QA onaylı şarkı bulunamadı! YouTube paylaşımı durduruldu.")
                    return
            else:
                song = select_next_song_concept(force_language=args.language if b_idx == 0 else "otomatik")

            print(
                f"🎵 [{b_idx + 1}/{batch_n} Seçilen Şarkı]: {song['flag']} {song['language_tr']} — "
                f"{song['artist']} - {song['title']} ({song['id']})"
            )

            audit = run_agent_team_pipeline_audit(song)
            print(
                f"🤝 [9-Ajanlı Otonom Şarkı Çeviri Kadrosu]: {audit['active_agents_count']}/9 Ajan Aktif | "
                f"Stüdyo: {audit['studio_backdrop']} | Durum: {audit['overall_status']}"
            )

            mp4_path = args.output if batch_n == 1 else os.path.join(out_dir, f"songtrai_reel_{song['id']}.mp4")
            render_info = render_songtrai_graphmotion_reel(song, output_mp4=mp4_path, precomputed_sync=pre_sync)
            print(f"🎬 [2K Saf Beyaz Stüdyo GraphMotion Reels Hazır]: {render_info}")

            # Kesin Kalite Devre Kesicisi (%100 Türkçe Çeviri + Doğrulanmış 0.00sn Vokal Senkronu + Bütünlük Testi)
            if args.youtube_publish:
                use_hook_intro = os.environ.get("SONGTRAI_ENABLE_HOOK_INTRO", "0").strip() == "1"
                if use_hook_intro and not render_info.get("voice_hook_enabled"):
                    print("🛑 [KALİTE DEVRE KESİCİ]: Sesli Hook aktif değil! YouTube paylaşımı durduruldu.")
                    return
                if not render_info.get("sync_verified"):
                    print("🛑 [KALİTE DEVRE KESİCİ]: Vokal-söz senkronizasyonu %100 doğrulanamadı! YouTube paylaşımı durduruldu.")
                    return

            if not args.no_telegram_publish:
                deliver_songtrai_package_to_telegram(song, video_mp4_path=mp4_path, out_dir=out_dir)

            if args.youtube_publish:
                yt_res = publish_song_to_youtube_gufteai(song, video_path=mp4_path, slot_label=args.slot)
                print(f"📺 [YouTube (@gufteai) Yayın Sonucu]: {yt_res}")
                analytics = run_gufteai_channel_analytics(last_upload_result=yt_res)
                report_html = format_youtube_telegram_control_report(song, yt_res, analytics)
                with open(os.path.join(out_dir, "5_youtube_analytics_report.txt"), "w", encoding="utf-8") as rf:
                    rf.write(report_html)
                if not args.no_telegram_publish:
                    for cid in load_target_chat_ids(song):
                        tg_api(
                            "sendMessage",
                            data={"chat_id": cid, "text": report_html[:4000], "parse_mode": "HTML"},
                        )
    finally:
        if lock_file and os.path.exists(lock_file):
            try:
                os.remove(lock_file)
            except Exception:
                pass


if __name__ == "__main__":
    main()
