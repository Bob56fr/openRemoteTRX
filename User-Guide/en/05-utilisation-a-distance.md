# 5. Using the station remotely (outside the local network)

The station does not manage the network: it listens on an address and a port, and protects access with a username
and password. You choose how your phone reaches it from outside. The full technical guide:
https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant.md

## 5.1 Choose: VPN or open port

| | A. VPN (recommended) | B. Open port on the box |
|---|---|---|
| Principle | a VPN links the phone to the station's network | the box forwards an Internet port to the station |
| Examples | WireGuard (often built into the box), Tailscale, OpenVPN | box + domain name + recognised certificate |
| Visible from the Internet | nothing | the login page |
| Audio (WebRTC, UDP) | goes through easily | often goes through, **not always** (strict box, address shared by the provider) |

Choose the VPN if in doubt: nothing is exposed, and the audio goes through.

Even simpler, with nothing to set up: **rf-diy.com Internet access** (5.5).

## 5.2 Option A: VPN

1. Install the VPN of your choice: server on the box or on the station PC, client on the phone.
   For Tailscale, a dedicated guide: https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant-tailscale.md
2. **One VPN profile per device**, never shared. Two devices on the same profile steal the link from each other:
   dropouts every 15 to 30 seconds.
3. If the VPN lands **on your local network** (VPN of the box): nothing to change on the station, use the same
   address as at home. If the VPN gives the station PC **a separate address** (Tailscale, WireGuard on the PC): run
   the wizard again (menu 2.1, network access) so that the certificate also covers this address, then pair the app
   again (menu 4.1).
4. On the phone, on 4G, VPN active: open the same page `https://<station-address>:8443`.

On Android, only one VPN can be active at a time. With **Android Auto**, route only the station's network through
the tunnel (not all traffic), otherwise the car refuses the link: detailed settings in the technical guide, section
“Android Auto et VPN”.

## 5.3 Option B: open port on the box

For those who know their box and certificates.

1. **Check that it is possible**: compare the “WAN” address of your box with the one given by a “what is my IP
   address” website. If they differ, your provider shares your address (CGNAT): no port can be opened, use a VPN.
2. A **domain name** pointing to your box (dynamic DNS if the address changes).
3. A **recognised certificate**: the simplest is an HTTPS proxy (Caddy) on the station PC, which obtains and renews a
   Let's Encrypt certificate by itself; the station then keeps listening locally. Example and settings in the
   technical guide, section “Option B”.
4. On the box, forward port 443 (TCP) to the station PC.

> **Safety.** With an open port, the **password is your only barrier**: long and unique for each account. The
> station slows down attempts (5 failures per minute and per origin, 30 per quarter of an hour and per account), but
> a stolen password allows transmitting in your allowed bands. The transmission safeguards stay active in all cases,
> and so does the transceiver's transmit timer (part 1).

## 5.4 Tests from outside

Phone **on 4G** (Wi-Fi off), dummy load on the transceiver:

1. The page opens (option B: padlock without warning).
2. A wrong password is refused.
3. The right password connects: frequency, S-meter, **received audio**.
4. Transmission on the dummy load: PTT, then **STOP**; then transmit and switch to airplane mode: back to receive.
5. If the page opens but the audio does not establish: UDP is not getting through (option B): switch to the VPN.

In case of repeated dropouts, menu 6.4 (network quality) says which segment fails: phone, mobile network, tunnel,
box or station.

## 5.5 Option C: Internet access (rf-diy.com), without router setup

For those who want neither to set up their router nor to install a VPN. The station **itself** opens an outgoing
connection to the rf-diy.com relay; your phone reaches it at an address like
`https://<identifier>.acces.rf-diy.com/` (long random identifier, never your callsign). Encryption is end to end
with the station's certificate: the relay never sees the content, and the password is still checked by the station.

1. Menu 4.7, “Turn on” (or the box of the wizard, menu 2.1, or of the express installation: unticked by
   default), then restart the station.
2. Access is **requested**: a minute after the start, menu 4.7, “Request access”. The form is prefilled with your
   callsign, locator and transceiver; add your e-mail address and a comment if you wish. A **6-digit code** arrives
   at that address (check the spam folder too): type it in the same menu (“Type the code received”). The rf-diy.com
   administrator then receives your request, with you in copy.
3. They accept it or refuse it with a reason; either way you receive an e-mail, and menu 4.7 shows the answer.
   Accepted: the station registers by itself and menu 4.7 shows its **address**; open it on the phone, over 4G as at
   home, and log in with your account. Refused: you can reply to the e-mail, or make a new request 24 hours later.
4. If all places are taken for now (free service, limited number of stations), menu 4.7 says so: the station asks
   for a place again by itself every 6 hours.
5. **Android app**: menu 4.7, “QR code for the app”; in the app, “Scan the QR code” on the stations screen.
   The QR code gives the address and the fingerprint of the **station key**: at every connection the app checks
   the certificate AND this key, so not even the relay could pretend to be your station. One QR code per operator
   account; no password in it. Android Auto works the same, without a VPN. A **message from the service**
   (maintenance, for example) is shown in menu 4.7, on the page and in the
   app (banner closed with a tap).
6. Every day, the station checks the public certificate logs (Certificate Transparency) for any certificate in
   its name issued for a key other than its own. If there is one, Internet access is CLOSED, an alert is sent (if
   phone alerts are set up, menu 3.5) and menu 4.7 explains it; the
   station also tells the rf-diy.com service, confirm it to its administrator; choice 7
   reopens access only if it is a former key of this station.

Your information (e-mail address, callsign, locator, transceiver, comment) is kept by rf-diy.com as long as the
station is registered; a station that has not connected for 60 days gets a notice by e-mail, and it is removed at
90 days.

Limits: **operators only** (a visitor account is refused on this path: visitors through the router or a VPN); the
console on the network (menu 4.6) never goes through it. “Unregister” (menu 4.7) removes the station from the relay
and erases its keys; a new registration will give a new address. The tests of 5.4 apply here too.
