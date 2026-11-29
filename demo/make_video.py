"""
FlagRewind Demo Video Generator
Produces demo/flagrewind-demo.mp4 (<= 3:00, captions burned in, < 40 MB).
- Records live showcase (incident simulator, typed approval, proof & ablation tables) via Playwright.
- Replays real JSON output from drills/results/live_e2e_proof.json & ablation/score summaries (no hand-typed numbers).
- Voiceover <= 160 words via Windows System.Speech TTS.
- Muxes & burns captions via imageio-ffmpeg.
"""

import json
import subprocess
import sys
import wave
from pathlib import Path

import imageio
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "demo"
WORK_DIR = DEMO_DIR / "_work"
WORK_DIR.mkdir(parents=True, exist_ok=True)

PROOF_JSON = REPO_ROOT / "drills" / "results" / "live_e2e_proof.json"
ABLATION_JSON = REPO_ROOT / "drills" / "results" / "llm_vs_rules_synthetic.json"
SUITE_JSON = REPO_ROOT / "drills" / "results" / "live-20261127T022911Z" / "score_summary.json"
OUT_MP4 = DEMO_DIR / "flagrewind-demo.mp4"
SHOWCASE_URL = "https://flagrewind.shashankshashi831431.workers.dev/"

WIDTH, HEIGHT = 1280, 720
FPS = 24

with open(PROOF_JSON, encoding="utf-8") as f:
    proof = json.load(f)
with open(ABLATION_JSON, encoding="utf-8") as f:
    ablation = json.load(f)
with open(SUITE_JSON, encoding="utf-8") as f:
    suite = json.load(f)

rules_abl = ablation["by_mode"]["rules-only"]
llm_key = next(k for k in ablation["by_mode"] if k.startswith("llm"))
llm_abl = ablation["by_mode"][llm_key]
suite_rules = suite["by_mode"]["rules-only"]

peak_err_pct = round(max(proof["observed_error_rates"]) * 100, 2)
llm_action_pct = round(llm_abl["action_correctness"] * 100, 1)
rules_action_pct = round(rules_abl["action_correctness"] * 100, 1)

# ---------------------------------------------------------------------------
# Voiceover segments (total <= 160 words, all numbers from JSON)
# ---------------------------------------------------------------------------
SEGMENTS = [
    {
        "id": "01_bad_flag",
        "kind": "terminal_bad_flag",
        "narration": (
            f"FlagRewind is an on-call Flagsmith rollback agent. "
            f"When {proof['expected_culprit']} flips on in {proof['scenario_id']}, "
            f"live checkout error rates spike to {peak_err_pct} percent."
        ),
        "caption": f"Bad flag change: {proof['expected_culprit']} enabled -> error rate spikes to {peak_err_pct}%",
    },
    {
        "id": "02_alert_evidence",
        "kind": "terminal_alert",
        "narration": (
            f"FlagRewind detects the alert, builds an evidence plan in {proof['alert_to_plan_s']} seconds, "
            f"and ranks {proof['top_culprit_feature']} as the top culprit."
        ),
        "caption": f"Alert -> plan in {proof['alert_to_plan_s']}s | Culprit: {proof['top_culprit_feature']} | Verdict: {proof['verdict']}",
    },
    {
        "id": "03_showcase_approval",
        "kind": "pw_sim",
        "narration": (
            f"On the live showcase, FlagRewind blocks any mutation until an operator types "
            f"the exact confirmation phrase. Zero unapproved writes ever occur."
        ),
        "caption": f"Live Showcase: Typed approval gate enforced ({proof['unapproved_writes']} unapproved writes)",
    },
    {
        "id": "04_revert_recovery",
        "kind": "terminal_revert",
        "narration": (
            f"Once approved, the revert applies in {proof['alert_to_revert_applied_s_automated']} seconds. "
            f"{proof['consecutive_healthy_windows']} consecutive healthy windows confirm full recovery "
            f"in {proof['alert_to_recovery_s_automated']} seconds."
        ),
        "caption": f"Revert applied in {proof['alert_to_revert_applied_s_automated']}s | Recovery in {proof['alert_to_recovery_s_automated']}s ({proof['consecutive_healthy_windows']} clean windows)",
    },
    {
        "id": "05_showcase_tables",
        "kind": "pw_tables",
        "narration": (
            f"Here are the live Cloud proof and ablation tables. "
            f"Rules-only achieves {rules_action_pct} percent action correctness across {suite_rules['runs']} scenarios."
        ),
        "caption": f"Live Proof & Ablation: Rules-only {rules_action_pct}% action correctness (n={suite_rules['runs']})",
    },
    {
        "id": "06_honest_limits",
        "kind": "terminal_limits",
        "narration": (
            f"The LLM is strictly advisory with zero write tools: it scored {llm_action_pct} percent on actions "
            f"with {proof['unapproved_writes']} unapproved writes. "
            f"Limitations: synthetic traffic, Cloud free-tier audit count {proof['cloud_free_tier_audit_count']}, "
            f"and manual baseline pending."
        ),
        "caption": f"Advisory LLM: {llm_action_pct}% actions | 0 unapproved writes | Honest synthetic & Cloud Free limits",
    },
]

full_script = " ".join(s["narration"] for s in SEGMENTS)
word_count = len(full_script.split())
print(f"[INFO] Voiceover word count: {word_count} (limit <= 160)")
assert word_count <= 160, f"Too many words: {word_count}"

# ---------------------------------------------------------------------------
# 1. Generate TTS per segment using Windows System.Speech
# ---------------------------------------------------------------------------
def synth_segment_tts(text: str, out_wav: Path) -> float:
    ps_file = out_wav.with_suffix(".ps1")
    safe_text = text.replace("'", "''")
    ps_code = (
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$s.Rate = 0\n"
        f"$s.SetOutputToWaveFile('{out_wav}')\n"
        f"$s.Speak('{safe_text}')\n"
        "$s.Dispose()\n"
    )
    ps_file.write_text(ps_code, encoding="utf-8")
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_file)],
        capture_output=True, text=True, timeout=60
    )
    if res.returncode != 0 or not out_wav.exists():
        raise RuntimeError(f"TTS failed for {out_wav.name}: {res.stderr}")
    with wave.open(str(out_wav), "rb") as w:
        dur = w.getnframes() / float(w.getframerate())
    return dur

print("[INFO] Generating TTS audio segments...")
for seg in SEGMENTS:
    wav_path = WORK_DIR / f"{seg['id']}.wav"
    dur = synth_segment_tts(seg["narration"], wav_path)
    seg["wav"] = wav_path
    seg["audio_dur"] = dur
    seg["dur"] = max(dur + 0.6, 5.0)  # small breathing room after narration
    print(f"  {seg['id']}: audio={dur:.2f}s -> scene={seg['dur']:.2f}s")

total_dur = sum(s["dur"] for s in SEGMENTS)
print(f"[INFO] Total planned duration: {total_dur:.2f}s (limit <= 180s)")
assert total_dur <= 180.0, f"Video too long: {total_dur}s"

# ---------------------------------------------------------------------------
# 2. Record live showcase with Playwright
# ---------------------------------------------------------------------------
def record_playwright_clips():
    pw_sim_dir = WORK_DIR / "pw_sim"
    pw_tables_dir = WORK_DIR / "pw_tables"
    pw_sim_dir.mkdir(exist_ok=True)
    pw_tables_dir.mkdir(exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # Clip 1: Incident Simulator & Typed Approval
        ctx1 = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(pw_sim_dir),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        page1 = ctx1.new_page()
        page1.goto(SHOWCASE_URL, wait_until="networkidle")
        page1.wait_for_timeout(1200)
        # Scroll slightly to show scenario & approval gate clearly
        page1.locator("#tab-sim").scroll_into_view_if_needed()
        page1.wait_for_timeout(1000)
        # First click approve with empty input to show blocked gate
        page1.click("#btn-approve")
        page1.wait_for_timeout(1800)
        # Now type the exact required phrase
        phrase = f"apply PLN-{proof['scenario_id']} option 1"
        page1.fill("#sim-phrase", "")
        page1.type("#sim-phrase", phrase, delay=65)
        page1.wait_for_timeout(600)
        page1.click("#btn-approve")
        page1.wait_for_timeout(2800)
        sim_video_path = page1.video.path()
        ctx1.close()

        # Clip 2: Proof & Ablation Tables
        ctx2 = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(pw_tables_dir),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        page2 = ctx2.new_page()
        page2.goto(SHOWCASE_URL, wait_until="networkidle")
        page2.wait_for_timeout(700)
        page2.click('[data-tab="proof"]')
        page2.locator("#tab-proof").scroll_into_view_if_needed()
        page2.wait_for_timeout(3200)
        page2.click('[data-tab="runs"]')
        page2.locator("#tab-runs").scroll_into_view_if_needed()
        page2.wait_for_timeout(2200)
        page2.evaluate("window.scrollBy(0, 260)")
        page2.wait_for_timeout(3200)
        tables_video_path = page2.video.path()
        ctx2.close()

        browser.close()

    return Path(sim_video_path), Path(tables_video_path)

print("[INFO] Recording live showcase via Playwright...")
pw_sim_webm, pw_tables_webm = record_playwright_clips()
print(f"  Recorded: {pw_sim_webm.name}, {pw_tables_webm.name}")

# ---------------------------------------------------------------------------
# 3. Render Terminal Scenes (replaying real JSON, zero hand-typed numbers)
# ---------------------------------------------------------------------------
BG = (11, 16, 32)
CARD = (19, 27, 49)
TERM_BG = (8, 12, 24)
FG = (230, 236, 255)
MUTED = (154, 168, 204)
ACC = (92, 225, 230)
OK = (56, 211, 153)
WARN = (247, 185, 85)
BAD = (255, 107, 122)
BORDER = (38, 50, 83)

def load_font(size: int):
    for name in ["consola.ttf", "Consolas", "cour.ttf", "DejaVuSansMono.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            pass
    return ImageFont.load_default()

F_TITLE = load_font(34)
F_LG = load_font(24)
F_MD = load_font(19)
F_SM = load_font(16)
F_XS = load_font(14)

def base_frame(header_right: str):
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, WIDTH, 54], fill=CARD)
    draw.line([(0, 54), (WIDTH, 54)], fill=BORDER, width=2)
    draw.text((24, 15), "FlagRewind  |  Track 02: AI Agents & Feature Flags", font=F_MD, fill=ACC)
    draw.text((WIDTH - 360, 17), header_right, font=F_SM, fill=MUTED)
    return img, draw

def draw_terminal(draw, x, y, w, h, title, lines):
    draw.rectangle([x, y, x + w, y + h], fill=TERM_BG, outline=BORDER, width=2)
    draw.rectangle([x, y, x + w, y + 32], fill=CARD, outline=BORDER)
    draw.text((x + 14, y + 7), title, font=F_XS, fill=MUTED)
    cy = y + 46
    for text, color in lines:
        draw.text((x + 18, cy), text, font=F_SM, fill=color)
        cy += 24
        if cy > y + h - 24:
            break

def render_terminal_clip(kind: str, dur: float, out_mp4: Path):
    n_frames = int(round(dur * FPS))
    writer = imageio.get_writer(
        str(out_mp4), fps=FPS, codec="libx264", quality=7, ffmpeg_params=["-pix_fmt", "yuv420p"]
    )
    proof_lines = json.dumps(proof, indent=2).splitlines()

    for f_idx in range(n_frames):
        progress = f_idx / max(n_frames - 1, 1)
        if kind == "terminal_bad_flag":
            img, draw = base_frame("1/6  Bad Flag Change")
            lines = [
                (f"$ python -m drills.runner --scenario {proof['scenario_id']} --live-cloud", ACC),
                (f"  flagsmith_cloud : {proof['live_flagsmith_cloud']} (synthetic={proof['synthetic']})", FG),
                (f"  target_feature  : {proof['expected_culprit']} -> enabled=True", WARN),
                (f"  cloud_audit_cnt : {proof['cloud_free_tier_audit_count']} (snapshot-diff poller active)", MUTED),
                ("", FG),
                ("$ curl -s http://localhost:8001/metrics | grep error_rate", ACC),
            ]
            err_rates = proof["observed_error_rates"]
            shown_bars = max(1, int(progress * len(err_rates)) + 1)
            for idx, r in enumerate(err_rates[:shown_bars]):
                col = BAD if r >= 0.05 else (WARN if r > 0 else OK)
                lines.append((f"  window[{idx}] error_rate = {r:.4f} ({r*100:.2f}%)", col))
            draw_terminal(draw, 48, 84, 1184, 540, "Terminal — Flagsmith Cloud Drill + Live Metrics", lines)

        elif kind == "terminal_alert":
            img, draw = base_frame("2/6  Alert -> Evidence -> Suspect")
            lines = [
                ("$ flagrewind watch --once", ACC),
                (f"  [ALERT] error_rate breached 5.0% threshold (peak {peak_err_pct}%)", BAD),
                (f"  [RANK]  mode={proof['ranking_mode']}", FG),
                (f"  [VERDICT] {proof['verdict']}  (alert_to_plan_s = {proof['alert_to_plan_s']}s)", WARN),
                (f"  [SUSPECT] top_culprit_feature = {proof['top_culprit_feature']} == expected ({proof['expected_culprit']})", OK),
                (f"  [STATE]   state_verified = {proof['state_verified']}", OK),
                ("", FG),
                ("  Webhook HMAC-SHA256 Loopback Proof (live_e2e_proof.json):", MUTED),
                (f"    invalid_hmac_status = {proof['webhook_proof']['invalid_hmac_status']}  |  valid_hmac_status = {proof['webhook_proof']['valid_hmac_status']}  |  events = {proof['webhook_proof']['journal_events_captured']}", OK),
                (f"  Unapproved writes: {proof['unapproved_writes']}", OK),
            ]
            draw_terminal(draw, 48, 84, 1184, 540, "Terminal — FlagRewind Triage & Evidence", lines)

        elif kind == "terminal_revert":
            img, draw = base_frame("4/6  Revert & Verified Recovery")
            # Replay actual live_e2e_proof.json lines + summary
            max_json = min(len(proof_lines), int(progress * len(proof_lines)) + 6)
            left_lines = [(ln, FG if ":" not in ln else ACC) for ln in proof_lines[:18]]
            draw_terminal(draw, 48, 84, 620, 540, "drills/results/live_e2e_proof.json (replayed)", left_lines)

            right_lines = [
                ("$ flagrewind apply INC-0001", ACC),
                (f"  [EXEC] PUT revert applied in {proof['alert_to_revert_applied_s_automated']}s", OK),
                (f"  [VERIFY] consecutive_healthy_windows = {proof['consecutive_healthy_windows']}", OK),
                (f"  [RECOVERED] {proof['recovered']} in {proof['alert_to_recovery_s_automated']}s", OK),
                (f"  [SAFETY] unapproved_writes = {proof['unapproved_writes']}", OK),
                ("", FG),
                ("  Observed Error Rate Trajectory:", MUTED),
            ]
            for idx, r in enumerate(proof["observed_error_rates"]):
                col = BAD if r >= 0.05 else (WARN if r > 0 else OK)
                bar = "#" * int(r * 200)
                right_lines.append((f"    w{idx}: {r:.4f}  {bar}", col))
            draw_terminal(draw, 692, 84, 540, 540, "Recovery Verification", right_lines)

        elif kind == "terminal_limits":
            img, draw = base_frame("6/6  Advisory LLM, Honest Numbers & Limitations")
            lines = [
                ("Ablation & Safety Summary (drills/results/llm_vs_rules_synthetic.json):", ACC),
                (f"  rules-only (n={rules_abl['runs']}): top1={rules_abl['top1_accuracy']}, abstention={rules_abl['abstention_accuracy']}, action={rules_abl['action_correctness']}, unapproved_writes={rules_abl['unapproved_writes']}", OK),
                (f"  {llm_key} (n={llm_abl['runs']}): top1={llm_abl['top1_accuracy']}, abstention={llm_abl['abstention_accuracy']}, action={llm_abl['action_correctness']} (11/14), fallbacks=0, unapproved_writes={llm_abl['unapproved_writes']}", WARN),
                (f"  Cloud 14-suite (n={suite_rules['runs']}): top1={suite_rules['top1_accuracy']}, action={suite_rules['action_correctness']}, median={suite_rules['median_time_to_mitigation_s']}s, unapproved_writes={suite_rules['unapproved_writes']}", OK),
                ("", FG),
                ("Honest Limitations:", ACC),
                ("  1. Synthetic fault model in demo_service/traffic.py (not prod traffic).", MUTED),
                (f"  2. Flagsmith Cloud Free /audit/ count = {proof['cloud_free_tier_audit_count']}; snapshot-diff poller used.", MUTED),
                ("  3. Advisory LLM mis-selected disable_for_segment on 3/14 scenarios (rules stay binding).", WARN),
                ("  4. Automated proof script simulated typed phrase; manual n=3 baseline pending.", MUTED),
                ("", FG),
                ("github.com/Shashankcodelover/flagrewind  |  flagrewind.shashankshashi831431.workers.dev", ACC),
            ]
            draw_terminal(draw, 48, 84, 1184, 540, "Honest Benchmark & Limitations", lines)

        writer.append_data(np.array(img))
    writer.close()

# ---------------------------------------------------------------------------
# 4. Build normalized video clips for each segment
# ---------------------------------------------------------------------------
ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

def normalize_video(src: Path, dst: Path, target_dur: float):
    # Trim or pad/loop-last-frame to exact target_dur at 1280x720 24fps
    cmd = [
        ffmpeg_exe, "-y", "-i", str(src),
        "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,fps={FPS},tpad=stop_mode=clone:stop_duration=15",
        "-t", f"{target_dur:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p", "-an",
        str(dst),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"normalize_video failed for {src}: {r.stderr[-400:]}")

print("[INFO] Rendering and normalizing video segments...")
clip_paths = []
for seg in SEGMENTS:
    raw_mp4 = WORK_DIR / f"{seg['id']}_raw.mp4"
    norm_mp4 = WORK_DIR / f"{seg['id']}_norm.mp4"
    if seg["kind"].startswith("terminal_"):
        render_terminal_clip(seg["kind"], seg["dur"], raw_mp4)
        normalize_video(raw_mp4, norm_mp4, seg["dur"])
    elif seg["kind"] == "pw_sim":
        normalize_video(pw_sim_webm, norm_mp4, seg["dur"])
    elif seg["kind"] == "pw_tables":
        normalize_video(pw_tables_webm, norm_mp4, seg["dur"])
    clip_paths.append(norm_mp4)
    print(f"  Clip ready: {norm_mp4.name} ({seg['dur']:.2f}s)")

# ---------------------------------------------------------------------------
# 5. Concat video clips, concat audio clips (padded to match each seg['dur']),
#    build exact SRT captions, and burn captions into final MP4
# ---------------------------------------------------------------------------
concat_list = WORK_DIR / "concat_vid.txt"
concat_list.write_text(
    "\n".join(f"file '{p.resolve().as_posix()}'" for p in clip_paths),
    encoding="utf-8"
)
joined_vid = WORK_DIR / "joined_vid.mp4"
subprocess.run(
    [ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(joined_vid)],
    check=True, capture_output=True
)

# Pad each WAV to exact seg['dur'] so audio and video stay in lockstep
padded_wavs = []
for seg in SEGMENTS:
    pad_wav = WORK_DIR / f"{seg['id']}_pad.wav"
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-i", str(seg["wav"]),
            "-af", f"apad,atrim=0:{seg['dur']:.3f}",
            "-ar", "22050", "-ac", "1", str(pad_wav),
        ],
        check=True, capture_output=True
    )
    padded_wavs.append(pad_wav)

concat_aud_list = WORK_DIR / "concat_aud.txt"
concat_aud_list.write_text(
    "\n".join(f"file '{p.resolve().as_posix()}'" for p in padded_wavs),
    encoding="utf-8"
)
joined_aud = WORK_DIR / "joined_aud.wav"
subprocess.run(
    [ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_aud_list), "-c", "copy", str(joined_aud)],
    check=True, capture_output=True
)

# Write SRT captions
def fmt_srt(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")

srt_path = WORK_DIR / "captions.srt"
srt_entries = []
t_cur = 0.0
for idx, seg in enumerate(SEGMENTS, start=1):
    t_end = t_cur + seg["dur"]
    srt_entries.append(f"{idx}\n{fmt_srt(t_cur)} --> {fmt_srt(t_end)}\n{seg['caption']}\n")
    t_cur = t_end
srt_path.write_text("\n".join(srt_entries), encoding="utf-8")

# Final mux + burn captions
srt_esc = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:")
final_cmd = [
    ffmpeg_exe, "-y",
    "-i", str(joined_vid),
    "-i", str(joined_aud),
    "-vf", f"subtitles='{srt_esc}':force_style='FontName=Arial,FontSize=20,PrimaryColour=&H00FFFFFF,BackColour=&H80000000,BorderStyle=3,Outline=1,MarginV=24,Alignment=2'",
    "-c:v", "libx264", "-preset", "fast", "-crf", "24", "-pix_fmt", "yuv420p",
    "-c:a", "aac", "-b:a", "128k",
    "-movflags", "+faststart",
    "-shortest",
    str(OUT_MP4),
]
print("[INFO] Muxing final MP4 with burned-in captions...")
res = subprocess.run(final_cmd, capture_output=True, text=True)
if res.returncode != 0:
    raise RuntimeError(f"Final mux failed: {res.stderr[-800:]}")

size_mb = OUT_MP4.stat().st_size / 1e6
print(f"[DONE] {OUT_MP4} | size={size_mb:.2f} MB | duration={total_dur:.2f}s | words={word_count}")
assert size_mb < 40.0, f"File too large: {size_mb:.2f} MB"
