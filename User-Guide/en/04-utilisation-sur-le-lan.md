# 4. Using the station on the local network

The local network is your home Wi-Fi or cable: the phone and the station sit behind the same internet box.

Three station pages open in the browser, each one separately, on its own port of the same address:

![Three station pages in the browser](images/applis.svg)

## 4.1 A fixed address for the station

In your box, **reserve an IP address** for the station PC (DHCP reservation). The certificate created by the wizard
carries the PC's address: if it changes, the browser and the app will no longer recognise it. After an address
change, run the wizard again (menu 2.1) to recreate the certificate.

The address to use is shown at the top of openRemoteTRX Console and by the diagnostic.

## 4.2 The web page

1. On the phone or a PC: `https://<station-address>:8443`
2. The browser reports an **unrecognised certificate**: this is expected (certificate created by your station, not
   by an authority). “Advanced”, then “Proceed”. This is done only once per device.
3. Log in with the account created by the wizard (Enter in the password field is enough).

> **Password remembered by the browser.** Chrome **never** saves a password on a page whose certificate is not
> recognised, even after “Proceed”. The solution: install once, on each device, your **station's authority**
> (below). After that, no more warning and the password is remembered.

### Install the station authority (once per device)

1. On the station, openRemoteTRX Console, menu **4.4** “Station HTTPS certificate”: choice **1** (recreate the certificate,
   signed by the station authority), then restart the station when the console offers it. The certificate
   fingerprint changes: **pair the Android app again** (menu 4.1).
2. On the device, open the station page: under the password, tap **“Install the station certificate”** (or open
   `https://<station-address>:8443/station-ca.crt`).
3. **Windows**: open the downloaded file, “Install Certificate”, “Current User”, “Place all certificates in the
   following store”, **“Trusted Root Certification Authorities”**, Finish, then accept the Windows warning. Close
   **all** Chrome windows and open it again.
   Careful: with “Automatically select the certificate store”, Windows puts it in “Personal”, where Chrome ignores it
   (address still struck through in red): install it again and choose the right store.
4. **Android**: Settings, Security (or “Security and privacy”), More security settings, Install from device storage
   (or “Encryption and credentials”), **“CA certificate”**, choose the downloaded file and confirm. Open Chrome
   again.
5. Open the page: no more warning; log in, Chrome offers to save the password.

> This authority can vouch **only** for private addresses (local network, VPN) and your station's names: even if its
> key were stolen, it could not impersonate another site (bank…) on your devices.

What you should see: frequency and mode following the transceiver, S-meter, received audio (tap the sound button if
the browser blocked it).

To **transmit**, the page needs the **microphone**: the browser asks for it at the first transmission. It only
offers it over HTTPS, hence the certificate.

> **Safety.** The PTT is a **toggle**: one press to transmit, one press to go back to receive. The state shown is the
> one the station confirms, never a guess. **STOP** cuts at any time. **STOP held for 3 seconds** (large countdown in the
> middle of the screen, releasing cancels) opens a window: “Disconnect”, or “Power off the transceiver remotely” (with a confirmation; only if
> remote power-on is in service, menu 2.8). A hidden page (other tab, locked screen) stops the transmission.
>
> **Transceiver off.** A red “RIG OFF” banner says so. If remote power-on is in service, your connection powers the
> transceiver on by itself: a window shows the steps (serial ports checked, command, start-up, read-back) and, if it
> fails, a clear message with “Retry” and “Continue without the rig”; the “Power on the rig” button of the banner
> does the same. An automatic reconnection never powers the transceiver on. The app does the same (its STOP cuts as
> soon as it is pressed); in the car, Android Auto shows “RIG OFF” or “POWERING ON THE RIG…” as the title.

### The login screen

After the splash image, the page shows the **"Connect to the station"** screen: user name, password, **Page model**
and language. Even before the password, three lights tell whether the **station** is reachable, its **version**, and
whether the **radio** is on, off or unknown (the station may decline to say: `[network] public_status` setting in
`station.toml`, on by default; it gives nothing else away). **"Microphone and sound…"** opens the microphone, sound
and link settings; **"Back to login"** returns to the screen.

### Two layouts: model A and model B

- **Model A**: the classic page, for phones, tablets and small windows.
- **Model B**: the **large landscape screen** layout for a computer (at least 1400 × 860 points). On the left, the
  usual column, arranged in two titled groups, **Receive** and **Transmit** (PTT, STOP, the "Transmit allowed"
  **padlock**, EQ and **Roger beep** in the Transmit group); in the centre, the **radio's spectrum** at the top and a
  **tabbed screen** below (SDR, SWR, Log, Cluster, TX audio, Recordings, Broadcast, FreeDV, SELCALL: only the
  functions your station offers); on the right, **Memories**, **Friends**, **Monitoring** and **SDR** tabs (SDR
  settings, present when the SDR tab is shown in the centre); at the top, **Open the console**, **Settings** and
  **Zoom**; at the bottom, a status bar (link, network, host, version, UTC time). A red dot on a tab marks a tool
  that can transmit. Beyond 2200 points wide, two tabs are shown side by side.

In model B:

- the **bar between the spectrum and the tabs** can be dragged with the mouse (or the up / down arrows) to share
  the height; a double-click restores the original split; it is remembered by the device;
- **Zoom** enlarges or reduces the whole page (50 to 200 %), like the browser zoom;
- the **⛶** icon right of the zoom switches the browser to **full screen** (press again or Esc to leave); to keep a window without address bar, tabs or favourites without full screen, open the page as an app: Chrome, menu ⋮ → “Cast, save and share” → “Create shortcut…” with “Open as window” ticked (or “Install page as app”); Edge, menu … → “Apps” → “Install this site as an app”;
- the **padlock** replaces the "Transmit allowed" box: closed and red, the page does not transmit; open and green,
  transmitting is allowed (same rule as before);
- **Roger beep** turns the station's roger beep on or off (the same setting as in the beeps section);
- **⧉** next to the **SDR**, **Cluster** and **Log** tabs: the SDR (waterfall and settings), the Cluster or the Log move into a **separate browser window**
  (large screen, second screen); in the page, the tab becomes "SDR ⧉" or "Cluster ⧉" (touch it to show the window) and **↩** puts it
  back; closing that window, or the page, also puts it back. Size and position are remembered by the device. If
  nothing opens, allow pop-ups for the station's page. Nothing that transmits is ever detached;
- **Volume** and **SQL** sliders side by side (Reception group): Volume = overall page volume, TRX and SDR audio together, remembered by the device; in the **SDR** section, **NB** follows **FIL** and **Listen to the SDR** gets a yellow outline while listening; the frequency keypad opens in the middle of the window;
- **Settings**: the sections are tabs, arranged by group (Audio, Functions, Display, Station, Troubleshooting); only
  one section is shown. **Network quality** and **CAT tracer** have a **⧉** that opens them in a large separate
  window (works as above);
- in the **SDR** settings, the listening frequency and the waterfall centre look like the radio's frequency:
  a **touch** (or a click) opens the keypad; the modes are buttons, **FIL** steps to the next filter, and **View** (width
  shown: 2 MHz, 1 MHz, 500, 250, 125, 62.5, 31 kHz, to see a station in detail; the narrower the view, the finer the detail: down to 8 Hz per point at 31 kHz, shown after the width), **Width**, **Antenna** and **lines/s** step to the
  next value at each press;
- the **test signal** (two tones, carrier) is in the **Broadcast** tab;
- to disconnect: **long press on STOP** (the Disconnect button stays in Settings, Audio section).

Choose in **Page model** (login screen, or Settings, Display section): **Automatic** (B on a large computer screen,
A elsewhere), **Model A** or **Model B**. The device remembers it. The change never happens during a transmission:
it waits for the return to receive. If you created your own layout with the designer, it wins and the page stays in
model A.

**Functions shown on this device** (Settings, Display section): untick an optional function to hide it (its tab
disappears); **"Show all"** brings them back. Hiding stops nothing and changes nothing on the station: a running
function is still signalled by its indicator. PTT, STOP and alerts are never hidden.

## 4.3 Several devices, several users

Simple rule: **one account per device**, named after the device (`PC`, `S25`, `tablet`…), even if they are all yours.
The same account opened on a second device **closes the connection of the first** (and cuts its transmission if it
was transmitting). With one account per device, the station knows which one is transmitting, and you can remove a
single device (lost phone) without touching the others.

Everything is done in menu **4.3 “Operator accounts”** of openRemoteTRX Console:

- **add** an account: username, password (Enter = a strong password is generated, write it down), then the
  **pairing QR code** of this account for the app;
- **change a password** (a forgotten password is replaced: the station does not know it in clear);
- **disable** an account (lost or lent phone), then enable it again;
- **delete** an account.

The station applies the changes within a few seconds, without restarting; the connection of an account that is
disabled, deleted or whose password changed is closed at once. The last active operator account can be neither
disabled nor deleted. Only one person can transmit at a time. For listeners without any control, prefer **visitors**
(menu 4.2, part 9).

## 4.4 The Android app

The app (“openRemoteTRX”, Android 10 or later) brings what the page cannot do: transmission that continues with the
screen off, headset button, Android Auto, driving mode.

1. Install the app (invitation-only testing, part 0).
2. On the station, menu **4.1**: openRemoteTRX Console shows the address, the accounts, the certificate fingerprint
   and a **QR code** (without password).
3. In the app: “**Scan the station's QR code**”. The address, username and fingerprint are filled in; enter the
   password.
4. Log in: same check as for the page (frequency, received audio), then a transmission test on a dummy load with
   STOP.

The certificate fingerprint protects the link: the app refuses a station whose certificate has changed. After a new
certificate (address change), do the pairing again.

> **Safety.** In the car, the phone's touch PTT is hidden (driving mode): use Android Auto, voice commands or the
> steering-wheel buttons, and obey the highway code.
