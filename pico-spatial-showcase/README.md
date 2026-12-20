# Nero 3D Avatar Showcase — PICO OS 6 Shared-Space Volumetric App (`pico-spatial-showcase`)

A native **Kotlin + Jetpack Compose Spatial UI (`PICO Spatial SDK 6.3.4`)** **Shared-Space Volumetric (`Form.Volumetric`, `style = 2`)** application designed specifically to run **side-by-side alongside PICO Connect / Virtual Desktop PC Streaming** on **PICO OS 6** headsets.

---

## Why Native Shared-Space Volumetric (`Form.Volumetric`) Instead of Exclusive WebXR?

On PICO OS 6, entering a browser `WebXR` session (`immersive-ar` or `immersive-vr`) switches the headset into **Exclusive Full-Space Mode**, hiding all other 2D/spatial windows — including your **PC Streaming virtual monitor**.

By building on **`PICO Spatial SDK 6.3.4` Shared-Space Volumetric `WindowContainer` (`pico.spatial.windowcontainer.style = 2`, `enableMaterialBackground = false`)**:
- Your **PC Streaming screen** stays completely visible and interactive in front of you.
- Launches **two independent native PICO OS 6 Shared-Space windows**, both equipped with **PICO OS 6's native C++ Bare-Hand Gaze+Pinch system grab bars** (`CaptionBarType.Default`):
  1. **`NeroAvatarShowcaseVolume` (`Form.Volumetric`, `1.00m × 1.75m × 1.00m`)**: Pure transparent 3D stereoscopic character stage — look at its bottom PICO bar and pinch with bare hands to place the 3D Avatar anywhere in your entire room!
  2. **`NeroControlPanelWindow` (`Form.Planar`, `460dp × 520dp`)**: Independent native PICO OS 6 2D glass panel spawned right beside the avatar — look at its bottom PICO bar and pinch with bare hands to drag, tilt, or park the Control Panel anywhere comfortable (within arm's reach for direct finger poking, or tucked beside your PC stream)!
- Whenever you click any of the **58 playable characters** (`37` *Arknights: Endfield* operators + `21` *Silver Palace* heroes), select any of the **34,520 movement or layered facial animations**, scrub the timeline, change playback speed (`0.25x–2.0x`), or switch **Anime Cel** vs **Standard PBR** on your **Windows PC browser (`http://localhost:3000`, authoritative `PC Master`)**, the **true 3D stereoscopic character standing beside your screen updates automatically in real time**!

---

## Key Features

1. **Zero-Config Live Sync with `web-showcase` (`:3000`):**
   - Automatically connects via `http://127.0.0.1:3000` (`adb reverse`), `http://<PC_LAN_IP>:3000` over Wi-Fi, or **1-tap parallel `/24` Wi-Fi subnet auto-discovery** (`Auto-Scan Wi-Fi`).
   - On-the-fly `xr-glb-builder.mjs` server pipeline transcodes `EXT_texture_webp` textures into cached alpha-preserving PNG/JPEG core glTF 2.0 assets and injects any decoded `EFA2` body motion + layered facial bone & morph tracks in **~15 ms**.
2. **90 FPS Multi-Mesh Facial `BlendShapeControllerComponent` + Skeletal Playback:**
   - Plays full-body skeletal animations via `AnimationPlaybackController` (`pause`, `resume`, `setSpeed`, real-time timeline `setTime` scrubbing) while interpolating 30 Hz FACS & UE5 `MorphTarget` facial curves at 90 FPS across all morph-enabled `SkinnedMesh` entities.
3. **Controller-Free Bare-Hand Placement & 360° Turntable Spin:**
   - **Move the 3D Avatar Anywhere in Your Room:** Look at the native PICO white grab bar directly beneath the 3D Avatar's pedestal and pinch-drag with bare hands — hardware-composited 90 FPS 6-DoF placement with zero jitter and no box clipping.
   - **Move the Control Panel Independently Anywhere:** Look at the native PICO white grab bar beneath the separate `NeroControlPanelWindow` glass window and pinch-drag it anywhere comfortable (if closed, tap `🎛 Open Control Panel` above the avatar to reopen it).
   - **Spin 360° with Bare Hands:** Pinch & slide your hand left/right directly on the 3D Avatar (uses a stationary hit cylinder + physical hand `inputDevicePose.rawPosition` tracking so eye-gaze micro-movements never cause feedback jitter!). Tap the avatar once to toggle `Play / Pause`.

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
