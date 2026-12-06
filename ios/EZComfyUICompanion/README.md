# EZ ComfyUI Companion for iOS

This is a lightweight iOS wrapper for the existing EZ ComfyUI Showcase web app.

## What it does

- Opens the existing web UI in a native `WKWebView`.
- Keeps cookies and login state in the default iOS website data store.
- Provides native back, forward, reload, and server URL settings controls.
- Registers with APNs and binds the device to the current WebView login so task and site notifications can arrive while the app is in the background.
- Allows `http://` URLs for local or LAN development during the first wrapper phase.

## Default server

The default URL is configured in `EZComfyUICompanion/Info.plist`:

```xml
<key>EZComfyUIServerURL</key>
<string>https://imdjj.cn:1313/comfy/</string>
```

You can also change the server from the in-app settings button.

## Build

Open `EZComfyUICompanion.xcodeproj` in Xcode and run the `EZComfyUICompanion` scheme on an iPhone or iPad simulator.

For device testing, set a real development team and make sure the configured server is reachable from the device. The default `https://imdjj.cn:1313/comfy/` address is suitable for a real iPhone; use a LAN address only for local development.

## APNs server configuration

Enable the Push Notifications capability for bundle ID `cn.imdjj.ezcomfyui.companion`, then place the Apple APNs auth key outside the repository. The default key path is:

```text
~/.config/ez-comfyui-showcase/apns-auth-key.p8
```

Start or restart the service with the non-secret identifiers and key-file location:

```bash
EZ_APNS_KEY_FILE="$HOME/.config/ez-comfyui-showcase/apns-auth-key.p8" \
EZ_APNS_KEY_ID="YOUR_KEY_ID" \
EZ_APNS_TEAM_ID="YOUR_TEAM_ID" \
./quick-start.sh restart
```

The `.p8` content must never be committed. `GET /api/push/status` reports whether the server has a complete APNs configuration and whether the current user has an active registered device.
