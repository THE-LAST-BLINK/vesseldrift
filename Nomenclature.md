To keep independent character development clean across Aseprite, Google Flow, and Unreal Engine 5.8 Paper2D without naming collisions or visual drift, lock down a single strict **naming grammar**, **visual/color system**, **8-direction camera/flipbook code**, and **animation state index** before anyone creates a file.

---

## 1. Master Project Nomenclature (Files, Folders & UE Assets)

Use `PascalCase` or `snake_case` consistently per layer—never mix spaces or special symbols. Keep every asset tied to its **Character ID (`CHAR_ID`)**, **8-Way Direction Code (`DIR`)**, **Animation State (`ANIM`)**, and **Frame Index (`FF`)**.

### Canonical Asset Pattern

* **Source / Working Sprite Sheet (Aseprite):**
`{CHAR_ID}_{ANIM}_{DIR}_sheet.aseprite`
* **Exported Diffuse / Albedo Sheet (UE 5.8 Paper2D):**
`T_{CHAR_ID}_{ANIM}_{DIR}_D.png`
* **Exported Emissive Mask Sheet (UE 5.8 Lumen/Glow):**
`T_{CHAR_ID}_{ANIM}_{DIR}_E.png`
* **Individual Sliced Sprite (Auto-sorted for Flipbook):**
`SP_{CHAR_ID}_{ANIM}_{DIR}_{FF}` (e.g., `SP_KAEL_RUN_NE_00`, `SP_KAEL_RUN_NE_01`)
* **Paper2D Flipbook Asset (UE 5.8):**
`PFB_{CHAR_ID}_{ANIM}_{DIR}` (e.g., `PFB_KAEL_RUN_NE`)
* **Google Flow Video / Cutscene Clip:**
`GF_{SCENE_OR_CHAR}_{CAM_OR_DIR}_{SHOT}_{VAR}` (e.g., `GF_AQUA_FLW_S02_V01.mp4`)

### Recommended IDs & Folder Structure

* **Core & Story Cast IDs:** `KAEL` (Kaelen Vance), `VANE` (Dr. Julian Vane), `BLND` (Blind Supersonic Fighter), `LUCK` (80yo Lucky Grandma), `RNGR` (Malnourished Runner), `BRWL` (Haryanvi Brawler), `SLPM` (Sleptomaniac Tycoon), `FISH` (Aquarium Goldfish), `PIGN` (Window Pigeon), `BOSS` (Syndicate Enforcer), `GOON` (Rookie Goon), `LABR` (Construction Laborer), `UNIN` (Egomaniac Union Leader).
* **Tech-Revamp 10 Cast IDs:** `FABR` (Scrap-Fabrication Engineer), `KINT` (Kinetic Afterimage Striker), `PNEU` (Pneumatic-Limb Runner), `TAGR` (Smart-Tag Courier), `GRAV` (Mag-Lev/Grav Intern), `DRNE` (Recon-Drone Handler), `NEUR` (Dual-Mode Neuro Operative), `BUFF` (Telemetry Rewind Archivist), `HOLO` (Hard-Light Decoyist), `OVRC` (Overclocked Reflex Runner).
* **Directory Layout:**
* `Art_Source/{CHAR_ID}/{ANIM}/` -> Aseprite `.aseprite` & frame exports
* `Game/Characters/{CHAR_ID}/Textures/` -> `_D.png` and `_E.png` sheets
* `Game/Characters/{CHAR_ID}/Sprites/{ANIM}/{DIR}/` -> `SP_*` assets
* `Game/Characters/{CHAR_ID}/Flipbooks/` -> `PFB_*` assets



---

## 2. 8-Direction Nomenclature & Flipbook Rules

In an isometric/2.5D game plane where `+X` is right/east and `+Y` is down/south (or screen-aligned isometric axes), standardize on **8 compass/screen directions** so every artist and Blueprint enum matches 1:1.

| Code | Direction Name | Screen / Isometric Vector | Flipbook Role |
| --- | --- | --- | --- |
| `S` | South (Front) | Toward viewer (`0, +1`) | Facing camera / front idle & telegraph |
| `SE` | South-East | Front-right (`+1, +1`) | Primary right-down isometric locomotion |
| `E` | East (Right) | Screen right (`+1, 0`) | Lateral right movement / horizontal strike |
| `NE` | North-East | Back-right (`+1, -1`) | Away-right isometric locomotion |
| `N` | North (Back) | Away from viewer (`0, -1`) | Back view / fleeing away from camera |
| `NW` | North-West | Back-left (`-1, -1`) | Away-left isometric locomotion |
| `W` | West (Left) | Screen left (`-1, 0`) | Lateral left movement / horizontal strike |
| `SW` | South-West | Front-left (`-1, +1`) | Primary left-down isometric locomotion |

### Flipbook Pipeline Rules (Aseprite -> UE 5.8 Paper2D)

* **Foot Anchor Lock:** Keep every frame's ground contact point aligned to your `y = 123` baseline inside `128 × 128 px` (or consistent cell bounds) so switching directions or flipbooks never causes vertical hopping.
* **Frame Numbering (`00`–`99`):** Zero-pad all indices (`00`, `01`, `02`...) so Unreal's auto-flipbook generator orders frames deterministically without `10` sorting before `02`.
* **Durations in the Flipbook:** Keep raw drawn frames clean and control anticipation/impact hold times inside the Paper2D Flipbook keyframe durations rather than duplicating identical PNGs unless an Aseprite tag requires it.
* **Mirroring Policy:** Do **not** silently flip `E` into `W` if a character has asymmetric tech (like a single-arm gauntlet, shoulder drone, or offset strap)—draw true `W`, `NW`, and `SW` sheets whenever silhouette asymmetry matters.

---

## 3. Animation State Nomenclature (`ANIM` Codes)

Use short, uppercase verb/state codes so Blueprint state machines and animation tables stay readable:

* **Locomotion & Stance:** `IDLE` (base idle), `BRTH` (stressed/low-stamina/drowsy idle), `WALK` (standard move), `RUN` (sprint/dash), `JMP` (jump/leap), `FALL` (airborne descent), `LAND` (landing/recoil recovery).
* **Combat, Tech & Interaction:** `ATK1` / `ATK2` (primary/combo attack), `ABIL` (signature tech/gadget activation), `BLK` / `EVD` (block/dodge/roll), `INTR` (interact/hack/haul/eavesdrop).
* **Status, Possession & Failure:** `HIT` (damaged/staggered), `STUN` (overheated/dizzy/locked), `SWTCH_IN` / `SWTCH_OUT` (Tether/possession entry & exit), `KO` (downed/rewind trigger).

---

## 4. Character Design Pattern & Color Mixture for Google Flow Videos

In **Google Flow** (using reference "ingredients", start/end frames, and Scene Builder continuity), every clip should reinforce **near-future gritty sci-fi** rather than fantasy/magic.

### Universal Character Design Pattern

* **Silhouette First:** Give each character one unmistakable outline read (overcoat collar, heavy braces, hard hat, gauntlets, drone pack, or pneumatic struts) that holds up at small Paper2D scale.
* **Grounded Tech Over Magic:** Every "super" trait reads as physical hardware, neural telemetry, optics, hydraulics, or environmental physics—never spell circles, runes, or mystical spirits.
* **Two-Pass Readability (`_D` + `_E`):** Keep main clothing and armor in readable mid-tones with dark ink/cel edges, and reserve high-saturation emissive accents strictly for active tech states (sensors, thrusters, neural tethers, overheat vents).

### Rough Color Mixture & Palette Ratio

* **70% Base / Environment-Tied Neutrals:** Slate charcoal, weathered gunmetal, muted olive/khaki fabric, scuffed concrete grey, and warm workwear tan so characters don't visually clash with futuristic urban/industrial sets.
* **20% Character Signature Hue:** One distinct material color per character (e.g., rust-crimson rig, royal-blue workwear, plum lab coat, high-vis safety orange, or pinstripe dark slate) to separate roster members at a glance.
* **10% High-Chroma Tech / State Accents (`_E` Glow):**
* **Cyan / Ice-Blue:** Neural tether, acoustic/seismic sensors, active recon/scan states.
* **Violet / Magenta:** Rival/villain cipher tech, override/hack signals.
* **Amber / Crimson-Orange:** Overheat warnings, suspicion/alert spikes, heavy kinetic impact.


* **Google Flow Prompt Formula:** Lock `[Art Style: 2D stylized cel-shaded game art with crisp ink linework] + [Character ID & Outfit/Tech] + [Camera/Direction tag] + [Action & Lighting/Emissive state] + [Clean background or grounded near-future set]` across shots so Scene Builder and frame-to-frame generations stay consistent.

---

## 5. Google Flow Camera & Dimension Naming (`GF_*`)

When generating videos or reference motion clips in Google Flow, tag the camera angle and movement explicitly so you know which clips map to 2D flipbook extraction vs. cutscenes/story beats:

* **Camera Angles (`CAM`):**
* `ISO` — Isometric 3/4 elevated game view (~35–45° pitch)
* `TRN` — Orthographic/level turntable or side-on profile
* `OTS` — Over-the-shoulder / close tactical framing
* `LOW` — Low-angle heroic/intimidating framing
* `TOP` — High/top-down scouting or hazard view


* **Camera Motion (`MOV`):**
* `FIX` — Locked/static camera (best for clean animation reference/flipbook slicing)
* `TRK` — Tracking/follow shot
* `PAN` / `TILT` — Horizontal pan or vertical tilt
* `DLZ` — Dolly/zoom push or pull



Example Flow filename: `GF_KINT_ISO-SE_FIX_ATK1_V01.mp4` (Kinetic Striker, Isometric South-East, fixed camera, combo attack 1, version 01).

---

Which character (`KAEL`, `VANE`, or one of the 10 tech-revamped characters) would you like to generate a complete **asset sheet & animation table** for using this exact nomenclature?

[Unreal Engine 5 Tutorial - Paper 2D and ZD - 05. Flipbooks](https://www.youtube.com/watch?v=OJfld0tTJks) walks through turning sprite frames into Unreal Paper2D Flipbooks and tuning frame timing and attack anticipation.