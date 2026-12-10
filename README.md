# Storyverse

Storyverse turns a Nepali story idea into a vertical short-film package:
- 9:16 reel (1080 × 1920)
- Nepali narration and on-screen scene captions
- original instrumental score with voice-driven music ducking
- poster, social caption, posting notes and visual credits

## Run locally

Install Python 3.11+, FFmpeg, FluidSynth and a General MIDI soundfont.

```bash
python -m pip install -r requirements.txt
export GEMINI_API_KEY="your-key"
python storyverse.py --theme "an old letter from a father working abroad"
```

For an offline pipeline smoke test:

```bash
python storyverse.py --demo
```

The demo still needs FFmpeg, FluidSynth, the soundfont and a Noto Sans Devanagari font. Set `STORYVERSE_FONT` to the font file if it is not found automatically.

## GitHub Actions

Run **Actions → Storyverse reel → Run workflow**. Add `GEMINI_API_KEY` as a repository/environment secret. Optional ElevenLabs configuration:
- Secret: `ELEVENLABS_API_KEY`
- Repository/environment variable: `ELEVENLABS_VOICE_ID`

If ElevenLabs is unavailable, the generator falls back to the Nepali Edge TTS voice configured by `STORYVERSE_VOICE`. An invalid ElevenLabs key/permission now fails clearly instead of silently hiding an authentication error.

## Continuity and caching

Each generated story receives a versioned `visual_bible.json` with a stable story ID, cast description, style palette and continuity rules. Each scene stores a prompt assembled from the same bible. The current no-cost illustration fallback already reuses a consistent mother/child design; stock footage is still sourced independently and cannot guarantee character identity.

Narration and procedural fallback illustrations are cached under `cache/` using content-derived SHA-256 keys. GitHub Actions restores and saves that cache between runs. Changing the narration, voice selection or scene content creates a new cache key.

Nepali text normalization applies Unicode NFC, expands common NPR/Rs currency labels and converts ASCII digits to Devanagari digits. It intentionally does **not** guess Nepali number/date words; for natural spoken narration, write amounts and dates out in the story text.

## Current limitations

- This version does not yet call an AI image or image-to-video provider. LTX/Wan adapters are not wired into the production workflow; no paid generation service is called.
- Character prompts and the visual bible are saved for continuity, but stock footage cannot preserve the same face across scenes.
- Captions are currently scene-level Devanagari cards. The engine exposes optional local Whisper word timestamps, but word-highlight ASS captions are not yet connected to the final render.
- Whisper is optional and is not installed in the standard workflow because it adds a large model/runtime dependency.
- The reel workflow is manual-dispatch; daily scheduled publishing is intentionally disabled.

## Tests

```bash
python -m py_compile storyverse.py storyverse_engine.py
python -m unittest discover -s tests -v
```
