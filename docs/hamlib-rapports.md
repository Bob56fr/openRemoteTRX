# Reports for the Hamlib developers (draft)

Drafts prepared from measurements made with an Icom IC-7300MK2 while building openRemoteTRX.
Where to send: the mailing list `hamlib-developer@lists.sourceforge.net` (see https://github.com/Hamlib/Hamlib, README);
the repository also has a GitHub issue tracker: check CONTRIBUTING.md before choosing. One subject per message.
Before sending: attach the full `rigctld -vvvvv` log of a failing run, and re-check items 2 and 3 against the
current master branch.

---

## 1. `async=1` on Windows: replies shift, wrong frequency returned as success, `T 0` fails (IC-7300MK2)

**Setup**
- Hamlib 4.7.2, Windows 11, rigctld, model 3094 (IC-7300MK2), USB CI-V port A (COM8), 115200 baud, CI-V address B6h,
  "CI-V USB Echo Back" ON on the radio.
- `rigctld -m 3094 -r COM8 -s 115200 -C async=1,multicast_data_addr=127.0.0.1,multicast_data_port=4572,multicast_cmd_addr=0.0.0.0`

**What happens**
1. During `rig_open`, every read fails immediately with `port_read_sync_data(): WaitForMultipleObjects() error`
   (the async reader thread does not seem to be running yet).
2. Hamlib then concludes "USB echo off", although echo is ON on the radio.
3. From then on, replies are shifted against requests: `cmd x25 != buf x03`, `unknown async? read again`.
4. A wrong frequency is returned **as a success**: `f` answers `65190` while the radio is on 6 519 000 Hz.
5. `T 0` fails: `icom_check_ack: command timed out (0x14)`, `RPRT -5`.
6. With echo turned OFF on the radio, rigctld does not answer at all.

**Without `async=1`**, with the same radio, port and speed, everything works (frequency, mode, PTT, levels).

**Why it matters**: a frequency read that is wrong but reported as a success, and a PTT-off command that fails, are
serious for remote-control software (we refuse to transmit when in doubt, but other programs may not).

**Expected**: either async works on Windows, or `rig_open` fails cleanly when the async reader cannot be started;
the echo detection should not run before the reader is ready.

Attached: full `rigctld -vvvvv` log (to add).

---

## 2. IC-7300MK2 (model 3094): IP+ not declared, manual notch frequency without range

**Setup**: Hamlib 5.0.0~git 2026-10-19T18:09:55Z SHA=fa0ed6d6a, Debian 13, `rigctl -m 3094 -u` (no radio needed).

**Observed in `dump_caps`**
- `Get functions` / `Set functions`: `NB COMP VOX TONE TSQL SBKIN FBKIN ANF NR MON MN LOCK RIT SCOPE TUNER XIT
  TRANSCEIVE SPECTRUM SPECTRUM_HOLD SEND_MORSE SEND_VOICE_MEM OVF_STATUS` — **no `AIP`** (IP+), although the radio
  has an IP+ key (CI-V command to be confirmed in the IC-7300 CI-V reference).
- `Set level: ... NOTCHF_RAW(0.000000..0.000000/0.000000)`: the manual notch position has an empty range, so a client
  cannot offer a sensible control for it.
- Inconsistent attenuator description: `Attenuator: 20dB` but `Set level: ATT(0..12/0)`. A client that trusts the
  range cannot set the only real value (20 dB). Same pattern for the preamp: `Preamp: 1dB 2dB` (which are in fact
  P.AMP 1 and 2) next to `PREAMP(0..20/10)`.
- Bandwidths for USB/LSB/PKTUSB/PKTLSB: `Normal 2.4 kHz, Narrow 1.8 kHz, Wide 3.0 kHz` only, while the radio's IF filter
  can be set up to 3.6 kHz in SSB. (We are measuring which widths `M USB <width>` actually applies; results to add.)

**Request**: declare `AIP` for the IC-7300 family if it is supported by the CI-V command set, and give `NOTCHF_RAW`
(or `NOTCHF`) a usable range for this model.

---

## 3. (Minor) PTT read-back sometimes served from cache

With rigctld (model 3094, no async), `rig_get_ptt` sometimes returns immediately (`elapsed=0ms`) without
`icom_get_ptt` in the log. For safety software that re-reads PTT to confirm the radio really left transmission,
knowing whether a value comes from the cache matters. Is there a supported way to force a fresh read (cache
timeout setting for PTT)?

---

## 4. FTDX10 (model 1042, Hamlib 4.7.2, Windows): `COMP` function and level

> NOT SENT YET (2026-12-16): no Hamlib issue mentions it, and master still leaves the FTDX10 out of the `PR0…` lists
> of `newcat_set_func` / `newcat_get_func`. To be replaced by the ticket made by `scripts/hamlib_issue.py` from the
> Autotest targeted test « comp » (step 553), which tells which values (0 / 1 or 1 / 2) the radio really uses.

Measured on 2026-11-16 (USB, CP2105 Enhanced port, 38400 baud, rigctld with `-C cache_timeout=0`):

- `u COMP` sends `PR;`; the radio answers `?;`, newcat treats it as "Rig busy" and retries 3 times: **2.45 s**, then
  `RPRT -9`. Every other read takes about 40 ms (`f`, `m`, `t`, `l STRENGTH`, `u NB`, `u NR`, `u TUNER`, `u ANF`,
  `u MN`, `u RIT`, `u XIT`). `COMP` is listed in both "Get functions" and "Set functions".
- `l COMP` reads 0; `L COMP 0.5` is accepted and read back as 0.5, but `L COMP 0` is refused (`RPRT -14`) although
  dump_caps declares `COMP(0.000000..1.000000/0.010000)`; `L COMP 0.01` works.
- Also seen: "PTT type: None" while "Can set PTT: Y"; `get Tuning Step` declared but refused (`RPRT -11`);
  `BAND_SELECT` / `BANDSELECT` refused; `BKINDL` accepted but not read back; frequencies of 29 kHz and 61 MHz
  accepted outside the declared RX range; `STRENGTH` (-48) and `VD_METER` (13.4) outside their declared ranges.

**Request**: use the FTDX10 form of the processor command (or drop `COMP` from its get functions), avoid the busy
retries on a definite `?;`, and fix the lower bound of the `COMP` level.

## 5. IC-7300MK2 (model 3094, Hamlib 4.7.2, Windows): `p KEYERTYPE` crashes rigctl / rigctld

Measured on 2026-11-18 (USB, CI-V port A, 115200 baud). `KEYERTYPE` is listed in "Get parameters" by dump_caps.

- `rigctl -m 3094 -r COM8 -s 115200 p KEYERTYPE` ends with a **segmentation fault** (exit code 139); the same read sent
  to `rigctld` kills the rigctld process (the client sees the connection reset, the port stops listening).
- The radio is not affected (still in receive, frequency unchanged); every other declared parameter reads fine
  (`BACKLIGHT`, `BEEP`, `TIME`, `SCREENSAVER`, `AFIF`), and `ANN` is refused with `RPRT -1`.

**Request**: fix the crash (or drop `KEYERTYPE` from the IC-7300MK2 get parameters). A read declared by dump_caps
should never be able to kill rigctld: one client then takes the radio control away from every other client.

## 6. Icom (seen on IC-7300MK2, model 3094, Hamlib 4.7.2, Windows): `NB` level range declared 0..10 but written as 0..1

`dump_caps` declares `Set level: ... NB(0.000000..10.000000/1.000000)` for the IC-7300MK2, but `icom_set_level`
converts the value as a 0..1 float (x 255) into CI-V `14 12` (0000 to 0255 = 0 to 100 %). Any value above 1 gives an
impossible BCD value and the rig answers NG:

```
rigctl -m 3094 -r COM8 -s 115200 l NB L NB 0.5 l NB L NB 5
0.760784          (read: 14 12 -> 01 94)
0.498039          (L NB 0.5 accepted)
Command rejected by the rig   (L NB 5: RPRT -9)
```

A client that trusts the declared range (0..10) cannot set the NB level above 10 % of its scale. Expected: declared
range `NB(0.000000..1.000000/...)` for Icom backends (like `NR`), or a conversion that matches the declared range.
The same refusal was seen on an IC-705 (model 3085), not traced yet. Workaround in openRemoteTRX 0.211.0: the range is
corrected to 0..1 for Icom models.

## 7. IC-7100 (model 3070, Hamlib 4.7.2, Windows): attenuator declared 20 dB, the rig only has 12 dB

`rigctl -m 3070 -u` declares `Attenuator: 20dB`, but the level range says `ATT(0..12/0)`, and the IC-7100 CI-V reference
(full manual, command `11`: `00` = OFF, `12` = 12 dB attenuator) only has 12 dB. Setting the declared value is refused:

```
l ATT      -> 0
L ATT 20   -> RPRT -9 (rejected by the rig)
L ATT 12   -> accepted (openRemoteTRX-Autotest 0.10.0, mode B fallback)
```

Expected: `.attenuator = { 12, RIG_DBLIST_END }` for the IC-7100 (like its level range). Seen on 2026-11-23 with a real
IC-7100 (openRemoteTRX-Autotest, mode B). Note: the IC-7300MK2 shows the opposite inconsistency (list 20 dB right,
range 0..12 wrong), see section 1.

## 8. IC-7300MK2 (model 3094, Hamlib 4.7.2, Windows): `l ATT` sometimes crashes rigctld

Seen twice on 2026-11-23 (openRemoteTRX-Autotest, mode B: its own rigctld, USB CI-V port A, 115200 baud, one client).

- Run 1: `l ATT` -> 0, `L ATT 20`, `l ATT` -> 20, `L ATT 0` (all `RPRT 0`), then the next `l ATT` never answers: after
  ~2.8 s the rigctld **process is gone** (connection reset, port closed). Restarted, `l ATT` reads 0 again.
- Run 2: the very FIRST `l ATT` of the session kills rigctld the same way (~2.8 s, nothing written before).
- Other runs read and write `ATT` without trouble: the crash is intermittent. The radio is never affected (receive,
  attenuator as set).

**Request**: same family as section 5 (`p KEYERTYPE`): a read should never be able to kill rigctld. We can provide a
`rigctld -vvvvv` trace on request.

