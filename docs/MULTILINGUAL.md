# AutoClipper Multilingual Captions & Quality Guide (`docs/MULTILINGUAL.md`)

> **Multilingual transcription and font styling guide.**  
> Honest evaluation of Whisper ASR accuracy, font shaping, and rendering support across languages.

---

## 1. Executive Summary

AutoClipper supports local multilingual speech-to-text and caption generation using OpenAI's **Faster-Whisper large-v3** and **CTranslate2**. 

All processing runs 100% locally on your machine with zero cloud translation fees or data transmission. Because speech recognition accuracy varies widely across language families and dialects, we maintain an **honest quality matrix** below:

---

## 2. Verified Language Quality Matrix

| Language | ISO Code | Script Family | ASR Quality | Tested Font | Verification Status | Accuracy & Practical Notes |
|---|---|---|---|---|---|---|
| **English** | `en` | Latin | **Good** | Montserrat ExtraBold | **Verified** | Benchmark baseline. Word-level timestamp accuracy $< 0.1$s. |
| **Hindi** | `hi` | Devanagari | **Good** | Noto Sans Devanagari | **Verified** | High accuracy on formal speech and interviews; handles Hinglish loanwords smoothly. |
| **Nepali** | `ne` | Devanagari | **Usable** | Noto Sans Devanagari | **Verified** | Standard spoken Nepali recognized accurately; informal slang or fast speech occasionally omitted. |
| **Spanish** | `es` | Latin | **Good** | Montserrat ExtraBold | **Verified** | Robust across regional accents (Castilian, Mexican, Argentine). |
| **French** | `fr` | Latin | **Good** | Montserrat ExtraBold | **Verified** | Handles liaison and contractions (`c'est`, `l'amour`) reliably. |
| **German** | `de` | Latin | **Good** | Montserrat ExtraBold | **Verified** | Long compound noun boundaries handled with high fidelity. |
| **Portuguese** | `pt` | Latin | **Good** | Montserrat ExtraBold | **Verified** | High accuracy across Brazilian and European dialects. |
| **Japanese** | `ja` | CJK (Kanji/Kana) | **Good** | Noto Sans CJK JP | **Verified** | Accurate transcription; tokenization handled via morphological splits. |
| **Chinese (Mandarin)** | `zh` | CJK (Simplified) | **Usable** | Noto Sans CJK SC | **Verified** | High character accuracy; punctuation cadence varies slightly by speaker. |
| **Arabic** | `ar` | Arabic (RTL) | **Usable** | Noto Sans Arabic | **Verified** | Modern Standard Arabic (MSA) is strong; local bidi visual shaping applied for ASS compatibility. |
| **Urdu** | `ur` | Perso-Arabic (RTL) | **Usable** | Noto Nastaliq Urdu | **Verified** | Spoken vocabulary matches Hindi phonology closely; right-to-left layout applied. |
| **Others (100+ langs)** | Various | Various | **Untested** | Montserrat Fallback | **Untested** | Standard Whisper multilingual models operate, but quality is not guaranteed without local validation. |

---

## 3. Script Detection & Font Resolution

AutoClipper automatically inspects generated caption texts using `detect_script()` in `src/autoclipper/multilingual.py`.
- **Devanagari (Nepali/Hindi):** Captions automatically swap font styling from Latin Montserrat to `Noto Sans Devanagari` to prevent tofu/missing glyph boxes.
- **Arabic / Persian / Urdu:** Automatically applies bidirectional right-to-left visual reordering (`shape_text_bidi`) so that words render from right-to-left on vertical mobile screens while preserving numbers in natural order.
- **CJK (Japanese/Chinese):** Subtitle font sizes and padding are adapted to accommodate monospace character widths.
