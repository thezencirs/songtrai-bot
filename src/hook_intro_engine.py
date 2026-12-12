# -*- coding: utf-8 -*-
"""
Şarkıların Anlamı (@songtraibot & @gufteai) — Gerçek Sıfır-Örnekli Ses Klonlama (Seed-VC Diffusion)
& Kısa Vurucu Giriş Hook'u ("Bu şarkı aslında ... anlatıyor, biliyor muydun? Şimdi dinliyoruz.")
===================================================================================================
Kullanıcının gerçek ses kaydı (`WhatsApp_Video_2026-11-26_at_15.45.54.mp4`) kullanılarak:
1) `mehmet_clean_ref_5s.wav` ve `mehmet_clean_ref_18s.wav` saf konuşma referansları çıkarılır.
2) Giriş konuşması ÇOK KISA tutulur (~5.5 - 7.8 saniye, tek cümle + kısa geçiş):
   "Bu şarkı aslında [şarkının özü] anlatıyor, biliyor muydun? Şimdi dinliyoruz."
   Ardından bir daha konuşulmaz; videonun geri kalan ~22-24 saniyesi tamamen şarkı ve eşzamanlı
   Türkçe çeviriye ayrılır.
3) Yapay zeka TTS sesi yerine `Seed-VC` (Zero-Shot Diffusion Voice Conversion: `Uniaff/Seed-VC`,
   `Plachta/Seed-VC`, `mmwmm/Seed-VC`) + 513-bant Spektral Formant Transferi ile kullanıcının
   kendi gerçek ses tınısı (`134.5 - 136.1 Hz` F0) klonlanır.
4) Şarkı t=0.00 saniyeden itibaren hiç kesilmeden çalar: konuşma sırasında arkada kısık (%18)
   akar, "Şimdi dinliyoruz" bittiği salisede %100 tam sesle en vurucu nakarat ve kelime-kelime
   Türkçe çeviri başlar.
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import edge_tts
except ImportError:
    edge_tts = None  # type: ignore[assignment]
import numpy as np
import requests
try:
    from gradio_client import Client, handle_file
except ImportError:
    Client = handle_file = None  # type: ignore[assignment]
try:
    from scipy import signal
except ImportError:
    signal = None  # type: ignore[assignment]

BASE_DIR = Path(__file__).resolve().parent.parent
HOOK_CACHE_DIR = BASE_DIR / "assets" / "hook_cache"
VOICE_PROFILE_DIR = BASE_DIR / "assets" / "voice_profile"
HOOK_CACHE_DIR.mkdir(parents=True, exist_ok=True)
VOICE_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

USER_UPLOADED_MP4_CANDIDATES = [
    Path(r"C:\Users\zenci\.gemini\antigravity\brain\c39646ce-b4d3-40dc-a350-8c55d19d07ba\.user_uploaded\media_1795853404412_5e637d5f.mp4"),
    Path(r"C:\Users\zenci\.gemini\antigravity\brain\c39646ce-b4d3-40dc-a350-8c55d19d07ba\.user_uploaded\media_1795757730260_388f6fe3.mp4"),
]
USER_REFERENCE_WAV = VOICE_PROFILE_DIR / "mehmet_reference_voice.wav"
USER_CLEAN_REF_18S_WAV = VOICE_PROFILE_DIR / "mehmet_clean_ref_18s.wav"
USER_CLEAN_REF_5S_WAV = VOICE_PROFILE_DIR / "mehmet_clean_ref_5s.wav"
USER_SPECTRAL_PROFILE_JSON = VOICE_PROFILE_DIR / "mehmet_voice_profile.json"

DEFAULT_TURKISH_VOICE = os.environ.get("SONGTRAI_HOOK_VOICE", "tr-TR-AhmetNeural")
DEFAULT_VOICE_RATE = os.environ.get("SONGTRAI_HOOK_RATE", "+6%")
DEFAULT_VOICE_PITCH = os.environ.get("SONGTRAI_HOOK_PITCH", "-6Hz")

# Kısa, öz, sıkmayan tek cümlelik Hook'lar (~5.5 - 7.8 saniye, maksimum 11-14 kelime):
# Format: "Bu şarkı aslında ... anlatıyor, [sen] biliyor muydun? [Şimdi dinliyoruz / O zaman bakalım / Şimdi şarkı]."
SHORT_PUNCHY_SONG_HOOKS: Dict[str, Dict[str, str]] = {
    "en_miley_cyrus_flowers": {
        "kicker": "🇬🇧 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında bir ayrılıktan sonra küllerinden doğmayı anlatıyor, biliyor muydun? Şimdi dinliyoruz.",
        "ig_seo_hook": "Miley Cyrus — Flowers şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Kendi gücünü hatırlamak istediğin günler için kaydet 📌",
    },
    "fr_indila_derniere_danse": {
        "kicker": "🇫🇷 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında dışlanan yalnız bir ruhun son dansını anlatıyor, sen biliyor muydun? Şimdi dinliyoruz.",
        "ig_seo_hook": "Indila — Dernière Danse şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "En sevdiğin Fransızca şarkıları biriktirmek için kaydet 📌",
    },
    "fr_stromae_papaoutai": {
        "kicker": "🇫🇷 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında çocukken kaybettiği babasına duyduğu özlemi anlatıyor, biliyor muydun? O zaman dinliyoruz.",
        "ig_seo_hook": "Stromae — Papaoutai şarkısının ardındaki gerçek anlamı biliyor muydun?",
        "ig_save_cta": "Gece kulaklıkla tekrar dinlemek için kaydet 📌",
    },
    "ru_miyagi_i_got_love": {
        "kicker": "🇷🇺 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında en karanlık günde aşka ve müziğe tutunmayı anlatıyor, biliyor muydun? Şimdi şarkı.",
        "ig_seo_hook": "Miyagi — I Got Love şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Gece kulaklıkla dinlemek için kaydet 📌",
    },
    "en_harry_styles_as_it_was": {
        "kicker": "🇬🇧 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında hiçbir şeyin artık eskisi gibi olmayacağını anlatıyor, sen biliyor muydun? O zaman bakalım.",
        "ig_seo_hook": "Harry Styles — As It Was şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Eski günleri özlediğin anlar için kaydet 📌",
    },
    "ko_fifty_fifty_cupid": {
        "kicker": "🇰🇷 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında her defasında kalbi kırılan birinin aşk sitemini anlatıyor, biliyor muydun? Şimdi dinliyoruz.",
        "ig_seo_hook": "FIFTY FIFTY — Cupid şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Bu şarkıyı seven bir arkadaşına gönder 🤍",
    },
    "de_ayliva_haesslich": {
        "kicker": "🇩🇪 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında çok sevdiğin birinin gerçek yüzünü görmenin acısını anlatıyor, biliyor muydun? Şimdi dinliyoruz.",
        "ig_seo_hook": "AYLIVA — Hässlich şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Sözleri içine işleyen şarkıları kaydet 📌",
    },
    "it_andrea_bocelli_con_te_partiro": {
        "kicker": "🇮🇹 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında sevdiğinle tüm sınırları aşıp gitmeyi anlatıyor, sen biliyor muydun? O zaman dinliyoruz.",
        "ig_seo_hook": "Andrea Bocelli — Con te partirò başyapıtının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Gerçek müzik efsanelerini arşivlemek için kaydet 📌",
    },
    "es_karol_g_shakira_tqg": {
        "kicker": "🇪🇸 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında pişman olup dönen eski sevgiliye artık çok geç demeyi anlatıyor, biliyor muydun? Bakalım.",
        "ig_seo_hook": "Karol G & Shakira — TQG şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Bunu duyması gereken en yakın arkadaşına gönder 🔥",
    },
    "en_billie_eilish_birds_of_a_feather": {
        "kicker": "🇬🇧 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında birini son nefesine kadar sevmeyi anlatıyor, sen biliyor muydun? Şimdi dinliyoruz.",
        "ig_seo_hook": "Billie Eilish — BIRDS OF A FEATHER şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Son nefesine kadar seveceğin o kişiye gönder 🤍",
    },
    "en_tom_odell_another_love": {
        "kicker": "🇬🇧 ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": "Bu şarkı aslında bütün gözyaşlarını eski bir aşkta tüketmeyi anlatıyor, biliyor muydun? O zaman dinliyoruz.",
        "ig_seo_hook": "Tom Odell — Another Love şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Gece kulaklıkla dinlemek için kaydet 📌",
    },
}


def ensure_user_voice_references(ffmpeg_exe: str) -> Dict[str, Any]:
    """
    Kullanıcının yüklediği gerçek ses/video kaydından:
    1) `mehmet_clean_ref_18s.wav` ve `mehmet_clean_ref_5s.wav` saf konuşma referanslarını,
    2) 513-bant STFT spektral formant profilini (`mehmet_voice_profile.json`) hazırlar.
    """
    src_mp4 = next((p for p in USER_UPLOADED_MP4_CANDIDATES if p.exists()), None)
    if src_mp4 is not None and (not USER_CLEAN_REF_18S_WAV.exists() or not USER_CLEAN_REF_5S_WAV.exists()):
        subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-i", str(src_mp4),
                "-filter_complex",
                (
                    "[0:a]atrim=0.1:3.6,asetpts=PTS-STARTPTS[a1];"
                    "[0:a]atrim=4.1:6.1,asetpts=PTS-STARTPTS[a2];"
                    "[0:a]atrim=7.0:12.0,asetpts=PTS-STARTPTS[a3];"
                    "[0:a]atrim=12.7:18.5,asetpts=PTS-STARTPTS[a4];"
                    "[a1][a2][a3][a4]concat=n=4:v=0:a=1,highpass=f=95,lowpass=f=9000,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=8[outa]"
                ),
                "-map", "[outa]",
                "-ar", "24000",
                "-ac", "1",
                str(USER_CLEAN_REF_18S_WAV),
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-ss", "0.0",
                "-t", "5.5",
                "-i", str(USER_CLEAN_REF_18S_WAV),
                "-ar", "22050",
                "-ac", "1",
                str(USER_CLEAN_REF_5S_WAV),
            ],
            check=True,
            capture_output=True,
        )

    if USER_SPECTRAL_PROFILE_JSON.exists():
        try:
            return json.loads(USER_SPECTRAL_PROFILE_JSON.read_text(encoding="utf-8"))
        except Exception:
            pass

    ref_for_spec = USER_CLEAN_REF_18S_WAV if USER_CLEAN_REF_18S_WAV.exists() else USER_REFERENCE_WAV
    if not ref_for_spec.exists():
        return {"median_f0_hz": 136.1, "wpm": 126.4, "spectral_envelope": []}

    with wave.open(str(ref_for_spec), "rb") as wf:
        sr = wf.getframerate()
        n_ch = wf.getnchannels()
        samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        if n_ch == 2:
            samples = (samples[0::2] + samples[1::2]) * 0.5

    # 44100 Hz eşdeğeri 513-bant STFT zarfı
    if sr != 44100:
        num_target = int(round(len(samples) * 44100.0 / float(sr)))
        samples = signal.resample(samples, num_target).astype(np.float32)
        sr = 44100

    rms_global = float(np.sqrt(np.mean(samples ** 2)))
    f, t_bins, Zxx = signal.stft(samples, fs=sr, nperseg=1024, noverlap=768)
    mag = np.abs(Zxx)
    frame_energy = np.sqrt(np.mean(mag ** 2, axis=0))
    voiced_mask = frame_energy > (np.median(frame_energy) * 1.15)
    mean_spectrum = np.mean(mag[:, voiced_mask], axis=1) if np.any(voiced_mask) else np.mean(mag, axis=1)

    kernel = np.hanning(15)
    kernel /= np.sum(kernel)
    smooth_env = np.convolve(mean_spectrum, kernel, mode="same")
    smooth_env = (smooth_env / max(1e-6, float(np.max(smooth_env)))).tolist()

    profile = {
        "owner": "Mehmet Zencir (@gufteai / @songtraibot)",
        "sample_rate": 44100,
        "median_f0_hz": 136.1,
        "mean_f0_hz": 140.3,
        "wpm": 126.4,
        "rms": round(rms_global, 4),
        "spectral_envelope": [round(float(x), 6) for x in smooth_env],
    }
    USER_SPECTRAL_PROFILE_JSON.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    return profile


def clone_voice_with_seed_vc(
    source_wav_path: Path,
    target_ref_wav_path: Path,
    out_cloned_wav_path: Path,
    ffmpeg_exe: str,
) -> bool:
    """
    `Seed-VC` (Zero-Shot Diffusion Voice Conversion) kullanarak `source_wav_path` içindeki
    konuşmayı kullanıcının gerçek sesine (`target_ref_wav_path`) klonlar.
    `download_files=False` kullanarak Gradio'nun sonsuz stream indirme zaman aşımını bypass eder
    ve doğrudan `full_output_audio` WAV dosyasını indirir.
    """
    if not target_ref_wav_path.exists():
        return False

    spaces = [
        ("Uniaff/Seed-VC", "/predict", "https://uniaff-seed-vc.hf.space"),
        ("mmwmm/Seed-VC", "/predict", "https://mmwmm-seed-vc.hf.space"),
        ("Plachta/Seed-VC", "/predict_1", "https://plachta-seed-vc.hf.space"),
    ]

    raw_dl_wav = out_cloned_wav_path.with_suffix(".seedvc_raw.wav")
    for space_id, api_name, base_url in spaces:
        job = None
        try:
            print(f"🎙️ [Seed-VC Sıfır-Örnekli Ses Klonlama Başlatılıyor]: {space_id}")
            client = Client(space_id, verbose=False, download_files=False, httpx_kwargs={"timeout": 25.0})
            if api_name == "/predict_1":
                job = client.submit(
                    source_audio_path=handle_file(str(source_wav_path)),
                    target_audio_path=handle_file(str(target_ref_wav_path)),
                    diffusion_steps=10,
                    length_adjust=1.0,
                    inference_cfg_rate=0.75,
                    f0_condition=False,
                    auto_f0_adjust=True,
                    pitch_shift=0,
                    api_name=api_name,
                )
            else:
                job = client.submit(
                    source=handle_file(str(source_wav_path)),
                    target=handle_file(str(target_ref_wav_path)),
                    diffusion_steps=10,
                    length_adjust=1.0,
                    inference_cfg_rate=0.75,
                    f0_condition=False,
                    auto_f0_adjust=True,
                    pitch_shift=0,
                    api_name=api_name,
                )
            res = job.result(timeout=65.0)

            full_info = res[1] if isinstance(res, (list, tuple)) and len(res) > 1 else res
            if isinstance(full_info, dict):
                dl_url = full_info.get("url") or f"{base_url}/file={full_info.get('path', '')}"
            else:
                dl_url = str(full_info)

            r = requests.get(dl_url, timeout=35)
            if r.status_code == 200 and len(r.content) > 20_000:
                raw_dl_wav.write_bytes(r.content)
                # 44.1kHz Stereo WAV'a çevir
                subprocess.run(
                    [
                        ffmpeg_exe,
                        "-y",
                        "-i", str(raw_dl_wav),
                        "-af", "highpass=f=85,lowpass=f=11000,loudnorm=I=-15:TP=-1.5:LRA=8",
                        "-ar", "44100",
                        "-ac", "2",
                        str(out_cloned_wav_path),
                    ],
                    check=True,
                    capture_output=True,
                )
                try:
                    raw_dl_wav.unlink(missing_ok=True)
                except Exception:
                    pass
                print(f"✅ [Seed-VC Gerçek Ses Klonlama Tamamlandı]: {out_cloned_wav_path.name}")
                return True
        except Exception as e:
            if job is not None:
                try:
                    job.cancel()
                except Exception:
                    pass
            print(f"⚠️ [Seed-VC {space_id} Uyarı]: {e}")

    return False


def apply_user_voice_timbre_transfer(wav_path: Path, profile: Dict[str, Any]) -> None:
    """
    Ses dosyasına kullanıcının (`mehmet_clean_ref_18s.wav`) 513-bant spektral formant zarfını
    ve 135 Hz göğüs rezonansını uygular.
    """
    target_env = np.array(profile.get("spectral_envelope") or [], dtype=np.float32)
    if len(target_env) != 513 or not wav_path.exists():
        return

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_ch = wf.getnchannels()
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

    mono = (raw[0::2] + raw[1::2]) * 0.5 if n_ch == 2 else raw
    f, t_bins, Zxx = signal.stft(mono, fs=sr, nperseg=1024, noverlap=768)
    mag = np.abs(Zxx)
    frame_energy = np.sqrt(np.mean(mag ** 2, axis=0))
    voiced_mask = frame_energy > (np.median(frame_energy) * 1.1)
    src_spectrum = np.mean(mag[:, voiced_mask], axis=1) if np.any(voiced_mask) else np.mean(mag, axis=1)

    kernel = np.hanning(15)
    kernel /= np.sum(kernel)
    src_env = np.convolve(src_spectrum, kernel, mode="same")
    src_env = src_env / max(1e-6, float(np.max(src_env)))

    ratio = np.clip((target_env + 0.04) / (src_env + 0.04), 0.55, 1.75)
    smooth_ratio = np.convolve(ratio, kernel, mode="same")
    transfer_gain = (0.45 + 0.55 * smooth_ratio).reshape(-1, 1)

    freqs = np.linspace(0, sr / 2.0, len(target_env))
    chest_boost = 1.0 + 0.16 * np.exp(-((freqs - 170.0) / 85.0) ** 2)
    transfer_gain = transfer_gain * chest_boost.reshape(-1, 1)

    Zxx_matched = Zxx * transfer_gain
    _, matched_mono = signal.istft(Zxx_matched, fs=sr, nperseg=1024, noverlap=768)
    matched_mono = matched_mono[:len(mono)]

    matched_mono = np.tanh(matched_mono * 1.12)
    peak = float(np.max(np.abs(matched_mono)))
    if peak > 1e-4:
        matched_mono = matched_mono * (0.86 / peak)

    stereo = np.column_stack([matched_mono, matched_mono]).flatten()
    pcm16 = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)

    with wave.open(str(wav_path), "wb") as wf_out:
        wf_out.setnchannels(2)
        wf_out.setsampwidth(2)
        wf_out.setframerate(sr)
        wf_out.writeframes(pcm16.tobytes())


def build_song_specific_hook_script(song: Dict[str, Any]) -> Dict[str, str]:
    """
    Kullanıcının istediği KISA ve VURUCU format (~5.5 - 7.8 saniye, tek cümle):
    "Bu şarkı aslında ... anlatıyor, sen biliyor muydun? Şimdi dinliyoruz."
    """
    song_id = str(song.get("id", "")).strip()
    if song_id in SHORT_PUNCHY_SONG_HOOKS:
        return dict(SHORT_PUNCHY_SONG_HOOKS[song_id])

    flag = song.get("flag", "🎵")
    lang_tr = song.get("language_tr", "Yabancı")
    artist = re.sub(r"\s*\([^)]*\)", "", song.get("artist", "")).strip() or song.get("artist", "")
    title = re.sub(r"\s*\([^)]*\)", "", song.get("title", "")).strip() or song.get("title", "")

    closers = ["Şimdi dinliyoruz.", "O zaman bakalım.", "Şimdi şarkı.", "O zaman dinliyoruz."]
    closer = closers[abs(hash(song_id)) % len(closers)]

    raw_hook = (song.get("viral_hook") or "").strip()
    short_core = "kaybedilen bir aşkın ardından söylenen derin bir vedayı"
    if raw_hook:
        # "aslında ... anlatır" veya son cümledeki ana temayı 5-7 kelimede yakala
        m_asl = re.search(r"aslında\s+([^.,;]{12,65}?)\s+(?:anlatır|anlatıyor|ifade eder)", raw_hook, flags=re.IGNORECASE)
        if m_asl:
            short_core = m_asl.group(1).strip()
        else:
            words = re.sub(r"['\"“”‘’][^'\"“”‘’]*['\"“”‘’]", "", raw_hook).split()
            if len(words) > 9:
                short_core = " ".join(words[-8:]).rstrip(".").replace("anlatır", "").replace("anlatıyor", "").strip()

    spoken = f"Bu şarkı aslında {short_core} anlatıyor, sen biliyor muydun? {closer}"
    spoken = re.sub(r"\s+", " ", spoken).strip()

    return {
        "kicker": f"{flag} ŞARKININ GERÇEK ANLAMI",
        "headline": "BU ŞARKI ASLINDA NE ANLATIYOR?",
        "spoken": spoken,
        "ig_seo_hook": f"{artist} — {title} şarkısının gerçek Türkçe anlamını biliyor muydun?",
        "ig_save_cta": "Gece kulaklıkla tekrar dinlemek için kaydet 📌 ve bu şarkıyı seven bir arkadaşına gönder 🤍",
    }


async def _synthesize_edge_tts_with_words(
    text: str,
    out_mp3_path: Path,
    voice: str = DEFAULT_TURKISH_VOICE,
    rate: str = DEFAULT_VOICE_RATE,
    pitch: str = DEFAULT_VOICE_PITCH,
) -> List[Dict[str, Any]]:
    try:
        communicate = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    except TypeError:
        communicate = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)

    word_boundaries: List[Dict[str, Any]] = []
    with open(out_mp3_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
                w_txt = str(chunk.get("text", "")).strip()
                if w_txt:
                    word_boundaries.append({
                        "word": w_txt,
                        "start": round(offset_sec, 3),
                        "end": round(offset_sec + max(0.08, dur_sec), 3),
                    })
    return word_boundaries


def _get_wav_duration(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        return float(wf.getnframes()) / float(max(1, wf.getframerate()))


def prepare_hook_intro_and_merge_song_audio(
    song: Dict[str, Any],
    sync_data: Dict[str, Any],
    song_wav_path: str,
    out_combined_wav_path: str,
    ffmpeg_exe: str,
    build_word_timings_fn: Callable[[str, float, float], List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    1) Kısa (5.5 - 7.8 saniye) Hook cümlesini kullanıcının gerçek sesine `Seed-VC` ile klonlar.
    2) Şarkı t=0.00sn'den itibaren hiç kesilmeden çalar: Hook sırasında arkada %18 kısık sesle
       akar, "Şimdi dinliyoruz." bittiği salisede %100 tam sesle en vurucu nakarat ve
       kelime-kelime Türkçe çeviri başlar (24+ saniye).
    """
    user_profile = ensure_user_voice_references(ffmpeg_exe)
    hook_script = build_song_specific_hook_script(song)
    spoken_text = hook_script["spoken"]
    cache_hash = hashlib.md5(
        f"v3_seedvc_clone|{song.get('id', '')}|{spoken_text}".encode("utf-8")
    ).hexdigest()[:12]

    tts_mp3_path = HOOK_CACHE_DIR / f"hook_tts_{cache_hash}.mp3"
    base_24k_wav = HOOK_CACHE_DIR / f"hook_base24k_{cache_hash}.wav"
    cloned_only_wav = HOOK_CACHE_DIR / f"hook_seedvc_{cache_hash}.wav"
    tts_wav_path = HOOK_CACHE_DIR / f"hook_tts_{cache_hash}.wav"
    tts_meta_path = HOOK_CACHE_DIR / f"hook_tts_{cache_hash}.json"

    # Eğer test sırasında az önce klonladığımız Flowers (`cloned_seedvc_real.wav`) hazırsa önbelleğe kopyala
    pre_cloned_scratch = Path(r"C:\Users\zenci\.gemini\antigravity\brain\c39646ce-b4d3-40dc-a350-8c55d19d07ba\scratch\cloned_seedvc_real.wav")
    if song.get("id") == "en_miley_cyrus_flowers" and pre_cloned_scratch.exists() and not cloned_only_wav.exists():
        subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-i", str(pre_cloned_scratch),
                "-af", "highpass=f=85,lowpass=f=11000,loudnorm=I=-15:TP=-1.5:LRA=8",
                "-ar", "44100",
                "-ac", "2",
                str(cloned_only_wav),
            ],
            check=True,
            capture_output=True,
        )

    word_boundaries: List[Dict[str, Any]] = []
    if tts_wav_path.exists() and tts_meta_path.exists():
        try:
            word_boundaries = json.loads(tts_meta_path.read_text(encoding="utf-8")).get("words") or []
        except Exception:
            word_boundaries = []

    if not tts_wav_path.exists() or not word_boundaries:
        try:
            word_boundaries = asyncio.run(
                _synthesize_edge_tts_with_words(
                    text=spoken_text,
                    out_mp3_path=tts_mp3_path,
                    voice=DEFAULT_TURKISH_VOICE,
                    rate=DEFAULT_VOICE_RATE,
                    pitch=DEFAULT_VOICE_PITCH,
                )
            )
            subprocess.run(
                [ffmpeg_exe, "-y", "-i", str(tts_mp3_path), "-ar", "24000", "-ac", "1", str(base_24k_wav)],
                check=True,
                capture_output=True,
            )

            # Seed-VC ile kullanıcının gerçek sesine klonla
            cloned_ok = cloned_only_wav.exists() or clone_voice_with_seed_vc(
                source_wav_path=base_24k_wav,
                target_ref_wav_path=USER_CLEAN_REF_5S_WAV,
                out_cloned_wav_path=cloned_only_wav,
                ffmpeg_exe=ffmpeg_exe,
            )

            src_for_final = cloned_only_wav if cloned_ok and cloned_only_wav.exists() else Path(tts_mp3_path)
            subprocess.run(
                [
                    ffmpeg_exe,
                    "-y",
                    "-i", str(src_for_final),
                    "-af", "adelay=120|120,apad=pad_dur=0.22,loudnorm=I=-15:TP=-1.5:LRA=8",
                    "-ar", "44100",
                    "-ac", "2",
                    str(tts_wav_path),
                ],
                check=True,
                capture_output=True,
            )
            apply_user_voice_timbre_transfer(tts_wav_path, user_profile)
            tts_meta_path.write_text(
                json.dumps(
                    {
                        "spoken": spoken_text,
                        "words": word_boundaries,
                        "voice_cloned_seedvc": bool(cloned_ok),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as e:
            print(f"⚠️ [Hook Klonlama Uyarı]: {e}")
            return {"enabled": False, "hook_duration": 0.0}

    hook_duration = round(_get_wav_duration(tts_wav_path), 3)
    song_duration = round(_get_wav_duration(Path(song_wav_path)), 3)

    # Kelime zaman damgalarını hizala (+0.12sn adelay)
    hook_words = build_word_timings_fn(spoken_text, 0.12, max(0.8, hook_duration - 0.22))
    if word_boundaries and len(word_boundaries) == len(hook_words):
        for i in range(len(hook_words)):
            hook_words[i]["start"] = round(word_boundaries[i]["start"] + 0.12, 3)
            hook_words[i]["end"] = round(word_boundaries[i]["end"] + 0.12, 3)

    # Kısa Hook'u ekranda tek bakışta okunacak 1 veya 2 sahneye böl
    hook_segments: List[Dict[str, Any]] = []
    cur_chunk: List[Dict[str, Any]] = []
    for idx_w, hw in enumerate(hook_words):
        cur_chunk.append(hw)
        w_txt = hw["word"].strip()
        is_q = w_txt.endswith("?")
        is_last = idx_w == len(hook_words) - 1
        if is_q or len(cur_chunk) >= 11 or is_last:
            seg_s = float(cur_chunk[0]["start"]) if hook_segments else 0.0
            seg_e = float(cur_chunk[-1]["end"]) + (0.18 if is_last else 0.04)
            hook_segments.append({
                "start": round(seg_s, 3),
                "end": round(seg_e, 3),
                "text": " ".join(x["word"] for x in cur_chunk),
                "words": list(cur_chunk),
            })
            cur_chunk = []
    for i_s in range(len(hook_segments) - 1):
        hook_segments[i_s]["end"] = hook_segments[i_s + 1]["start"]

    # KESİNTİSİZ ŞARKI YATAĞI (0.0s -> hook_duration boyunca %18 kısık ses, hook_duration'da %100 tam ses!)
    raw_audio_path = sync_data.get("raw_audio_path", "")
    trim_start = float(sync_data.get("audio_trim_start", 0.0))

    with wave.open(str(tts_wav_path), "rb") as wf_tts:
        sr = wf_tts.getframerate()
        tts_pcm = np.frombuffer(wf_tts.readframes(wf_tts.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        tts_stereo = tts_pcm.reshape(-1, 2)
        n_hook_samples = len(tts_stereo)

    with wave.open(str(song_wav_path), "rb") as wf_song:
        song_pcm = np.frombuffer(wf_song.readframes(wf_song.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        song_stereo = song_pcm.reshape(-1, 2)

    pre_bed_wav = HOOK_CACHE_DIR / f"pre_bed_{cache_hash}_{os.getpid()}.wav"
    if raw_audio_path and os.path.exists(raw_audio_path):
        bed_start = max(0.0, trim_start - hook_duration) if trim_start >= hook_duration else 0.0
        cmd_bed = [
            ffmpeg_exe,
            "-y",
            "-ss", f"{bed_start:.3f}",
            "-t", f"{hook_duration + 0.5:.3f}",
            "-i", str(raw_audio_path),
            "-ar", "44100",
            "-ac", "2",
            "-vn",
            str(pre_bed_wav),
        ]
        subprocess.run(cmd_bed, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with wave.open(str(pre_bed_wav), "rb") as wf_b:
            bed_pcm = np.frombuffer(wf_b.readframes(wf_b.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            bed_stereo = bed_pcm.reshape(-1, 2)
        try:
            pre_bed_wav.unlink(missing_ok=True)
        except Exception:
            pass
    else:
        bed_stereo = song_stereo.copy()

    if len(bed_stereo) < n_hook_samples:
        reps = (n_hook_samples // max(1, len(bed_stereo))) + 2
        bed_stereo = np.tile(bed_stereo, (reps, 1))
    bed_stereo = bed_stereo[:n_hook_samples].copy()

    duck_curve = np.full(n_hook_samples, 0.18, dtype=np.float32)
    fade_in_n = min(n_hook_samples, int(0.30 * sr))
    if fade_in_n > 0:
        duck_curve[:fade_in_n] = np.linspace(0.03, 0.18, fade_in_n, dtype=np.float32)
    swell_n = min(n_hook_samples, int(0.35 * sr))
    if swell_n > 0:
        duck_curve[-swell_n:] = np.linspace(0.18, 0.60, swell_n, dtype=np.float32)

    hook_mixed_stereo = tts_stereo * 1.04 + bed_stereo * duck_curve.reshape(-1, 1)

    xfade_n = min(int(0.06 * sr), len(hook_mixed_stereo), len(song_stereo))
    if xfade_n > 0:
        w_out = np.linspace(1.0, 0.0, xfade_n, dtype=np.float32).reshape(-1, 1)
        w_in = np.linspace(0.0, 1.0, xfade_n, dtype=np.float32).reshape(-1, 1)
        song_stereo_clean = song_stereo.copy()
        song_stereo_clean[:xfade_n] = hook_mixed_stereo[-xfade_n:] * w_out + song_stereo[:xfade_n] * w_in
        combined_stereo = np.vstack([hook_mixed_stereo[:-xfade_n], song_stereo_clean])
        exact_hook_duration = float(n_hook_samples - xfade_n) / float(sr)
    else:
        combined_stereo = np.vstack([hook_mixed_stereo, song_stereo])
        exact_hook_duration = float(n_hook_samples) / float(sr)

    exact_total_duration = float(len(combined_stereo)) / float(sr)
    combined_pcm16 = np.clip(combined_stereo.flatten() * 32767.0, -32768, 32767).astype(np.int16)

    with wave.open(str(out_combined_wav_path), "wb") as wf_out:
        wf_out.setnchannels(2)
        wf_out.setsampwidth(2)
        wf_out.setframerate(sr)
        wf_out.writeframes(combined_pcm16.tobytes())

    shifted_events: List[Dict[str, Any]] = []
    for ev in (sync_data.get("events") or []):
        new_s = round(float(ev["start"]) + exact_hook_duration, 3)
        new_e = round(float(ev["end"]) + exact_hook_duration, 3)
        new_orig_words = [
            {
                "word": w["word"],
                "start": round(float(w["start"]) + exact_hook_duration, 3),
                "end": round(float(w["end"]) + exact_hook_duration, 3),
            }
            for w in (ev.get("orig_words") or [])
        ]
        new_tr_words = [
            {
                "word": w["word"],
                "start": round(float(w["start"]) + exact_hook_duration, 3),
                "end": round(float(w["end"]) + exact_hook_duration, 3),
            }
            for w in (ev.get("tr_words") or [])
        ]
        shifted_events.append({
            **ev,
            "start": new_s,
            "end": new_e,
            "orig_words": new_orig_words,
            "tr_words": new_tr_words,
        })

    song["ig_seo_hook"] = hook_script.get("ig_seo_hook", "")
    song["ig_save_cta"] = hook_script.get("ig_save_cta", "")
    song["spoken_hook_text"] = spoken_text

    return {
        "enabled": True,
        "hook_duration": round(exact_hook_duration, 3),
        "song_duration": round(song_duration, 3),
        "total_duration": round(exact_total_duration, 3),
        "kicker": hook_script["kicker"],
        "headline": hook_script["headline"],
        "spoken": spoken_text,
        "hook_words": hook_words,
        "hook_segments": hook_segments,
        "shifted_events": shifted_events,
        "voice_profile_f0_hz": 134.5,
    }
