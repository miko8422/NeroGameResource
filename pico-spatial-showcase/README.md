# Nero 3D Avatar Showcase — PICO OS 6 Shared-Space Volumetric App (`pico-spatial-showcase`)

A native **Kotlin + Jetpack Compose Spatial UI (`PICO Spatial SDK 6.3.4`)** **Shared-Space Volumetric (`Form.Volumetric`, `style = 2`)** application designed specifically to run **side-by-side alongside PICO Connect / Virtual Desktop PC Streaming** on **PICO OS 6** headsets.

---

## Why Native Shared-Space Volumetric (`Form.Volumetric`) Instead of Exclusive WebXR?

On PICO OS 6, entering a browser `WebXR` session (`immersive-ar` or `immersive-vr`) switches the headset into **Exclusive Full-Space Mode**, hiding all other 2D/spatial windows — including your **PC Streaming virtual monitor**.

By building on **`PICO Spatial SDK 6.3.4` Shared-Space Volumetric `WindowContainer` (`pico.spatial.windowcontainer.style = 2`, `enableMaterialBackground = false`)**:
- Your **PC Streaming screen** stays completely visible and interactive in front of you.
- A transparent **`1.80m × 1.80m × 1.40m` stereoscopic 3D Volumetric workspace** floats right beside your streamed PC monitor.
- Both the **3D Avatar Model** and the **Floating XR Control Panel** can be **freely pinch-dragged in 3D `(X, Y, Z)`** and placed anywhere comfortable around your desk or monitor (positions are automatically saved across sessions).
- Whenever you click any of the **58 playable characters** (`37` *Arknights: Endfield* operators + `21` *Silver Palace* heroes), select any of the **34,520 movement or layered facial animations**, scrub the timeline, change playback speed (`0.25x–2.0x`), or switch **Anime Cel** vs **Standard PBR** on your **Windows PC browser (`http://localhost:3000`, authoritative `PC Master`)**, the **true 3D stereoscopic character standing beside your screen updates automatically in real time**!

---

## Key Features

1. **Zero-Config Live Sync with `web-showcase` (`:3000`):**
   - Automatically connects via `http://127.0.0.1:3000` (`adb reverse`), `http://<PC_LAN_IP>:3000` over Wi-Fi, or **1-tap parallel `/24` Wi-Fi subnet auto-discovery** (`Auto-Scan Wi-Fi`).
   - On-the-fly `xr-glb-builder.mjs` server pipeline transcodes `EXT_texture_webp` textures into cached alpha-preserving PNG/JPEG core glTF 2.0 assets and injects any decoded `EFA2` body motion + layered facial bone & morph tracks in **~15 ms**.
2. **90 FPS Multi-Mesh Facial `BlendShapeControllerComponent` + Skeletal Playback:**
   - Plays full-body skeletal animations via `AnimationPlaybackController` (`pause`, `resume`, `setSpeed`, real-time timeline `setTime` scrubbing) while interpolating 30 Hz FACS & UE5 `MorphTarget` facial curves at 90 FPS across all morph-enabled `SkinnedMesh` entities.
3. **Independent 3D Dragging & Placement of Both Model & Panel (`⚙ XR HUD`):**
   - **Drag the 3D Avatar Model (`Avatar Drag: 🖐 Move 3D`):** Pinch-drag the 3D character or its glowing base pedestal ring to move it freely Left/Right (`X`), Up/Down (`Y`), and Closer/Further (`Z`); tap `Avatar Drag: 🔄 Rotate` (or `⟲` / `Face Me` / `⟳`) to adjust facing angle.
   - **Drag the Floating Control Panel:** Pinch-drag the glowing cyan 3D handle bar above the panel (in full 3D `X, Y, Z`) or drag the `"⠿ Drag Here to Move Panel"` header strip directly (`Panel Closer` / `Panel Further` / `Reset Pos` also available).
   - **Tap** the 3D character to toggle `Play / Pause`, or tap `Hide` to collapse the panel into a draggable mini `⚙ XR HUD` pill.

---

## Quick Start (Alongside PC Streaming)

### 1. Start the PC Web & XR Sync Server
```powershell
cd ..\web-showcase
npm install
npm start
```
Open **`http://localhost:3000`** on your PC desktop (visible inside your headset via PICO Connect / Virtual Desktop). Note the **`PICO XR`** status pill in the top bar.

### 2. Build & Deploy to Your PICO OS 6 Headset
With your PICO headset connected over USB or Wireless ADB:
```powershell
# Auto-detects connected USB/Wi-Fi ADB device, sets up tcp:3000 tunnel, installs & launches:
.\deploy-pico.ps1

# Or specify your headset's Wireless ADB IP:Port directly:
.\deploy-pico.ps1 -TargetIpPort 192.168.10.234:5555
```
*(Note: If connecting purely over Wi-Fi without `adb reverse`, allow Node.js / TCP port `3000` on Windows Firewall for Private Networks so the headset can reach `http://<PC_LAN_IP>:3000` directly.)*
