// SPDX-License-Identifier: AGPL-3.0-or-later WITH AdditionRef-RF-DIY-SDRplay-linking-exception
// Copyright (C) 2026 RF-DIY.COM
//
// EXCEPTION DE LIAISON (article 7 de la GNU AGPL v3, accordée par le titulaire des droits, 2026-11-15) :
// RF-DIY.COM vous accorde en plus la permission de lier ce programme à la bibliothèque PROPRIÉTAIRE de l'API
// SDRplay (libsdrplay_api.so / sdrplay_api.dll, fournie et installée séparément par l'utilisateur) et de
// distribuer le résultat, sans que les conditions de l'AGPL s'appliquent à cette bibliothèque. Ce programme
// reste sous AGPL-3.0-or-later. Linking exception: RF-DIY.COM additionally permits linking this program with
// the proprietary SDRplay API library and distributing the result; the AGPL does not apply to that library.
//
// sdr-core : cœur natif du module SDR d'openRemoteTRX (docs/sdr-cahier-des-charges.md, lot S1a).
// - ouvre UN SDR désigné par son NUMÉRO DE SÉRIE (jamais « le premier trouvé », jamais un autre appareil) ;
// - calcule le waterfall (FFT liquid-dsp, moyenne, max par groupe de cases) et l'écrit sur la sortie standard
//   en trames binaires (format : docs/protocole.md § 18 et trxstation/sdr/frames.py) ;
// - lit des commandes texte sur l'entrée standard : « freq HZ », « gain LNA GR », « rate N », « quit » ;
//   étalonnage (lot AN2, docs/analyseur-signal-cahier-des-charges.md § 17) : « ant A|B » (entrée du RSP2 à la volée),
//   « meas MS » (relevé par bloc de FFT : porteuse sur la fréquence écoutée, bruit 5 kHz à côté, crête du convertisseur,
//   puis écart de fréquence de la porteuse) ; chaque changement de gain ou d'entrée est repéré à l'échantillon près.
//   Analyse du signal (lot AN3, § 10.1) : « iq 1 » envoie l'IQ décimé à 48 kHz autour de la fréquence écoutée
//   Fenêtre resserrée (1.4) : --decim D (2 à 32, SDRplay) = flux à --fs, convertisseur à fs × D ; avec --bw 300,
//   les stations hors de la fenêtre sont coupées avant le convertisseur (diffusion avec analyse du signal).
//   (trames de type 4, AVANT le filtre de canal : ±24 kHz), jamais l'IQ large bande.
// Canaux de fond (1.7, lot MC2a du bus de canaux, docs/canaux-cahier-des-charges.md § 17 ; 1.8 : canaliseur partagé
//   par FFT, lot MC2b, § 18 ; 1.9 : plusieurs fils de calcul pour la partie propre à chaque canal, lot MC2b-2,
//   § 21, --chan-threads, arrêtés par défaut : sans gain sur un i3-N300) : « chan open ID HZ MODE BW
//   AGC » / « chan close ID » démodulent d'autres fréquences de la bande en plus du canal écouté (FT8, SSTV en
//   veille…) ; trames de type 5 : 960 échantillons int16 à 48 kHz, numéro du canal, index et heure UTC du premier
//   échantillon À L'ANTENNE (retards de l'anneau et des filtres retranchés). Réception seule.
// Mode d'essai sans matériel : --iq-file FICHIER (IQ int16 entrelacés, rejoué en boucle au rythme réel).
// Compilation sans l'API SDRplay (essais) : -DSDR_NO_SDRPLAY.
// Clés RTL-SDR (étape 197) : -DSDR_RTLSDR -lrtlsdr (librtlsdr d'osmocom, GPL-2.0+ : compatible AGPL, sans exception
// de liaison) ; choix du pilote à l'exécution par --driver sdrplay|rtlsdr.
#include <complex.h>
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <liquid/liquid.h>
#ifndef SDR_NO_SDRPLAY
#include <sdrplay_api.h>
#endif
#ifdef SDR_RTLSDR
#include <rtl-sdr.h>
#endif

#define CORE_VERSION "1.9"
#define FRAME_MAGIC "ORS1"
#define FRAME_LINE 1
#define FRAME_JSON 2
#define FRAME_AUDIO 3         // son démodulé : 960 échantillons int16 à 48 kHz (20 ms)
#define FRAME_IQ 4            // IQ du canal (lot AN3) : 960 échantillons complexes float32 à 48 kHz (20 ms)
#define FRAME_CHAN 5          // canal de fond (1.7) : en-tête CHAN_HEAD puis 960 échantillons int16 à 48 kHz
#define AUDIO_RATE 48000
#define AUDIO_BLOCK 960
#define DB_MIN (-150.0f)      // dBFS de la valeur 0 d'une case
#define DB_STEP (0.5f)        // dB par pas (255 = -22,5 dBFS)
#define RING_BITS 21          // 2 097 152 échantillons complexes en attente au plus
#define RING_SIZE (1u << RING_BITS)
#define MAX_FFT_PER_LINE 64
#define ZOOM_MAX 64            // vrai zoom (1.5) : 1, 2, 4 … 64
#define ZFFT_MAX 8192         // FFT du vrai zoom : 2048 à 8192 cases, d'après le zoom et les lignes/s

// ---------------------------------------------------------------- réglages
static double g_fs = 2e6, g_freq = 7.1e6;
// décimation du RSP (1.4) : le flux reçu est à g_fs, le convertisseur tourne à g_fs × g_decim ; avec un filtre FI
// étroit (--bw 300), les fortes stations hors de la fenêtre sont coupées AVANT le convertisseur (analyse du signal)
static int g_decim = 1;
static int g_bw = 1536, g_lna = 2, g_gr = 50, g_fft = 4096, g_bins = 1024;
static double g_rate = 8.0;
static int g_zoom = 1;                  // zoom du waterfall : 1, 2, 4 … 64 (étape 200 ; 32 et 64 : 1.5, étape 542)
static double g_zoom_off = 0;           // centre de la fenêtre zoomée par rapport au centre du SDR (Hz)
static int g_nb = 0;                    // noise blanker : 0 = arrêt, 1 léger, 2 moyen, 3 fort (1.6, étape 544)
static char g_ant = 'A';
static int g_agc = 1;                   // AGC matériel de la FI (consigne AGC_SETPOINT_DBFS) : le SDR règle la réduction
#define AGC_SETPOINT_DBFS (-30)
static volatile int g_gr_now = -1;      // réduction de gain FI réellement appliquée (événement de l'API), -1 = inconnue
static volatile double g_gain_db = 0;   // gain total du récepteur selon l'API (dB)
static const char *g_serial = NULL, *g_iq_file = NULL;
static int g_driver = 0;                // 0 = SDRplay, 1 = RTL-SDR (--driver)

// ---------------------------------------------------------------- état partagé
static volatile sig_atomic_t g_stop = 0;
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cond = PTHREAD_COND_INITIALIZER;
static pthread_mutex_t g_out = PTHREAD_MUTEX_INITIALIZER;
static int16_t *g_ring;                 // I,Q entrelacés
static uint64_t g_head = 0, g_tail = 0; // écrit / lu (en échantillons complexes)
static uint64_t g_samples = 0, g_drops = 0, g_gaps = 0;
static int g_overload = 0;

// heure des échantillons (1.7) : un bloc arrive APRÈS son dernier échantillon, jamais avant ; pour chaque bloc,
// « heure d'arrivée - (index du bloc suivant) / fs » vaut l'origine vraie plus un retard variable : le minimum sur
// deux fenêtres de 10 s donne l'origine (et suit la dérive lente de l'horloge du SDR). g_skew : échantillons perdus
// (anneau plein, trou annoncé par le pilote) ajoutés à l'index pour que l'heure reste juste après un trou.
#define UTC_WINDOW_S 10.0
static double g_utc_min = 0, g_utc_prev = 0, g_utc_since = 0;   // origine en ns (double), début de la fenêtre
static int g_utc_have = 0;
static uint64_t g_skew = 0;
static volatile uint64_t g_lost_events = 0;                     // trous (pour le drapeau « gap » des canaux)

static double realtime_ns(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return t.tv_sec * 1e9 + t.tv_nsec; }

static void utc_note(uint64_t next_index) {
    /* Appelé sous g_lock à chaque bloc rangé : candidat de l'origine. */
    double now = realtime_ns(), cand = now - (double)(next_index + g_skew) * 1e9 / g_fs;
    if (!g_utc_have) { g_utc_min = g_utc_prev = cand; g_utc_since = now; g_utc_have = 1; return; }
    if (cand < g_utc_min) g_utc_min = cand;
    if (now - g_utc_since > UTC_WINDOW_S * 1e9) { g_utc_prev = g_utc_min; g_utc_min = cand; g_utc_since = now; }
}

static double utc_origin(void) {
    /* Origine (ns) : heure à l'antenne de l'échantillon d'index (virtuel) 0. */
    pthread_mutex_lock(&g_lock);
    double o = g_utc_min < g_utc_prev ? g_utc_min : g_utc_prev;
    pthread_mutex_unlock(&g_lock);
    return o;
}

// étalonnage (lot AN2) : demande de relevé (fil des commandes) et relevé en cours (fil principal)
#define MEAS_NOISE_OFF 5000.0           // bruit mesuré 5 kHz au-dessus de la porteuse
#define MEAS_BATCH 20                   // blocs par trame « meas »
static volatile int g_meas_req_ms = 0;
static struct {
    int left;                            // blocs restants
    double ph, phn;                      // phase courante des deux oscillateurs (continue d'un bloc à l'autre)
    double pr, pi_;                      // bin de la porteuse du bloc précédent (écart de fréquence)
    double dphi; long ndphi;
    int n; uint64_t at;                  // valeurs en attente, premier échantillon du lot
    float db[MEAS_BATCH], ndb[MEAS_BATCH], pk[MEAS_BATCH];
} M;

static void on_signal(int s) { (void)s; g_stop = 1; }   // rien d'autre ici : seul g_stop est sûr dans un signal

static double now_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

// ---------------------------------------------------------------- sortie en trames
static int write_frame(uint32_t type, const void *a, uint32_t na, const void *b, uint32_t nb) {
    uint8_t head[12];
    uint32_t len = na + nb;
    memcpy(head, FRAME_MAGIC, 4);
    memcpy(head + 4, &type, 4);             // petit-boutiste sur x86 / ARM : vérifié par frames.py (vecteurs)
    memcpy(head + 8, &len, 4);
    pthread_mutex_lock(&g_out);
    int ok = fwrite(head, 1, 12, stdout) == 12 && (na == 0 || fwrite(a, 1, na, stdout) == na)
             && (nb == 0 || fwrite(b, 1, nb, stdout) == nb) && fflush(stdout) == 0;
    pthread_mutex_unlock(&g_out);
    if (!ok) g_stop = 1;                    // module parti : on s'arrête
    return ok;
}

static void json_frame(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void json_frame(const char *fmt, ...) {
    char buf[1024];
    va_list ap; va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n > 0) write_frame(FRAME_JSON, buf, (uint32_t)(n < (int)sizeof buf ? n : (int)sizeof buf - 1), NULL, 0);
}

static void fatal(int code, const char *kind, const char *detail) {
    json_frame("{\"t\":\"error\",\"code\":\"%s\",\"detail\":\"%s\"}", kind, detail ? detail : "");
    exit(code);
}

// ---------------------------------------------------------------- anneau d'échantillons
static void ring_push(const int16_t *xi, const int16_t *xq, unsigned int n) {
    pthread_mutex_lock(&g_lock);
    if (g_head - g_tail + n > RING_SIZE) {      // traitement en retard : on jette ce bloc (compté)
        g_drops += n; g_skew += n; g_lost_events++;
    } else {
        for (unsigned int i = 0; i < n; i++) {
            uint64_t k = (g_head + i) & (RING_SIZE - 1);
            g_ring[2 * k] = xi ? xi[i] : 0;
            g_ring[2 * k + 1] = xq ? xq[i] : 0;
        }
        g_head += n;
        utc_note(g_head);
    }
    g_samples += n;
    pthread_cond_signal(&g_cond);
    pthread_mutex_unlock(&g_lock);
}

// ---------------------------------------------------------------- démodulation d'UN canal (lot S1b)
// Chaîne : NCO (canal ramené près de 0) -> rééchantillonnage vers 48 kHz -> filtre de canal (passe-bande complexe par
// décalage, passe-bas, décalage inverse) -> squelch (puissance du canal au-dessus du bruit estimé) -> AGC (sauf FM) ->
// démodulation (AM : enveloppe ; FM : discriminateur ; BLU / CW : partie réelle) -> int16, blocs de 20 ms.
// AGC (étape 191) : l'AGC de liquid-dsp ramène le signal à une énergie UNITÉ (set_signal_level n'est que son
// estimation de départ) : le son sortait écrêté. AGC propre : enveloppe à attaque de 2 ms et retombée de 0,5 s,
// crête ramenée à AGC_PEAK (environ -20 dBFS efficaces), gain plafonné (bruit seul pas gonflé sans fin).
#define AGC_PEAK 0.25f
#define AGC_FLOOR 1e-5f
enum { M_AM = 0, M_NFM, M_USB, M_LSB, M_CW };
static const char *MODE_NAMES[] = { "AM", "NFM", "USB", "LSB", "CW" };
#define CW_TONE_HZ 700.0
static pthread_mutex_t g_dlock = PTHREAD_MUTEX_INITIALIZER;
static int g_audio = 0;                  // démodulation demandée (quelqu'un écoute)
static int g_iq = 0;                     // IQ du canal demandé (analyse du signal, lot AN3)
static double g_dfreq = -1;              // fréquence écoutée (Hz) ; -1 = le centre
static int g_mode = M_USB, g_dbw = 2700; // mode et largeur du filtre (Hz)
static double g_sql = 0;                 // seuil du squelch en dB au-dessus du bruit ; 0 = toujours ouvert
static int g_dirty = 1;                  // réglages changés : chaîne refaite par le fil principal
static volatile int g_sql_open = 1;
static volatile double g_chan_db = -200, g_noise_db = -200;

static struct {
    int ready;
    nco_crcf nco, shift, unshift;            // shift et unshift avancent ensemble (phase cohérente)
    msresamp_crcf rs;
    firfilt_crcf lpf;
    freqdem fm;
    double center_shift;                 // décalage du passe-bande (Hz) à 48 kHz
    int mode;
    float complex *x, *y, *z;            // tampons
    unsigned int cap;
    int16_t out[AUDIO_BLOCK];
    unsigned int nout;
    float iq[2 * AUDIO_BLOCK];           // IQ du canal en attente (I, Q entrelacés)
    unsigned int niq;
    float dc;                            // AM : suppression de la composante continue
    float env;                           // AGC : enveloppe suivie (attaque rapide, retombée lente)
    double hang;                         // squelch : maintien après la fermeture
} D;

static int mode_of(const char *name) {
    for (int i = 0; i < 5; i++) if (!strcmp(name, MODE_NAMES[i])) return i;
    return -1;
}

static void demod_free(void) {
    if (!D.ready) return;
    nco_crcf_destroy(D.nco); nco_crcf_destroy(D.shift); nco_crcf_destroy(D.unshift); msresamp_crcf_destroy(D.rs);
    firfilt_crcf_destroy(D.lpf); freqdem_destroy(D.fm);
    D.ready = 0;
}

static void demod_build(void) {
    /* Refait la chaîne d'après les réglages (fil principal seulement). */
    pthread_mutex_lock(&g_dlock);
    double dfreq = g_dfreq; int mode = g_mode, bw = g_dbw;
    g_dirty = 0;
    pthread_mutex_unlock(&g_dlock);
    demod_free();
    double tone = mode == M_CW ? CW_TONE_HZ : 0.0;               // CW : porteuse entendue à 700 Hz
    double off = dfreq - g_freq - tone;
    D.nco = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(D.nco, (float)(2.0 * M_PI * off / g_fs));
    D.rs = msresamp_crcf_create((float)(AUDIO_RATE / g_fs), 60.0f);
    double lo, hi;                                               // passe-bande du canal à 48 kHz (Hz)
    switch (mode) {
    case M_USB: lo = 300; hi = bw; break;
    case M_LSB: lo = -bw; hi = -300; break;
    case M_CW:  lo = CW_TONE_HZ - bw / 2.0; hi = CW_TONE_HZ + bw / 2.0; break;
    default:    lo = -bw / 2.0; hi = bw / 2.0; break;           // AM, FM
    }
    D.center_shift = (lo + hi) / 2.0;
    float fc = (float)((hi - lo) / 2.0 / AUDIO_RATE);
    D.lpf = firfilt_crcf_create_kaiser(129, fc < 0.49f ? fc : 0.49f, 60.0f, 0.0f);
    D.shift = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(D.shift, (float)(2.0 * M_PI * D.center_shift / AUDIO_RATE));
    D.unshift = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(D.unshift, (float)(2.0 * M_PI * D.center_shift / AUDIO_RATE));
    D.fm = freqdem_create((float)(bw / 2.0 / AUDIO_RATE));
    D.mode = mode; D.dc = 0; D.nout = 0; D.niq = 0; D.hang = 0; D.env = 0;
    D.ready = 1;
}

static void demod_feed(const float complex *raw, unsigned int n) {
    /* n échantillons bruts du SDR -> son à 48 kHz, envoyé par blocs de 20 ms. */
    if (g_dirty || !D.ready) demod_build();
    unsigned int need = n + 64;
    if (D.cap < need) {
        free(D.x); free(D.y); free(D.z);
        D.x = malloc(sizeof(float complex) * need); D.y = malloc(sizeof(float complex) * need);
        D.z = malloc(sizeof(float complex) * need); D.cap = need;
    }
    nco_crcf_mix_block_down(D.nco, (float complex *)raw, D.x, n);
    unsigned int m = 0;
    msresamp_crcf_execute(D.rs, D.x, n, D.y, &m);
    if (!m) return;
    if (g_iq) {                                                  // IQ à 48 kHz, avant le filtre de canal (§ 10.1)
        for (unsigned int i = 0; i < m; i++) {
            D.iq[2 * D.niq] = crealf(D.y[i]); D.iq[2 * D.niq + 1] = cimagf(D.y[i]);
            if (++D.niq == AUDIO_BLOCK) {
                write_frame(FRAME_IQ, D.iq, sizeof D.iq, NULL, 0);
                D.niq = 0;
            }
        }
    }
    // filtre de canal : décalage vers 0, passe-bas, décalage inverse
    nco_crcf_mix_block_down(D.shift, D.y, D.z, m);
    firfilt_crcf_execute_block(D.lpf, D.z, m, D.z);
    double p = 0;
    for (unsigned int i = 0; i < m; i++) p += crealf(D.z[i]) * crealf(D.z[i]) + cimagf(D.z[i]) * cimagf(D.z[i]);
    double db = 10.0 * log10(p / m + 1e-30);                     // dBFS (entrée normalisée)
    g_chan_db = db;
    double dt = (double)m / AUDIO_RATE;
    if (g_noise_db < -190 || db < g_noise_db) g_noise_db = db;   // bruit : suit les creux tout de suite,
    else g_noise_db += 1.0 * dt;                                 // remonte lentement (1 dB/s)
    int open = g_sql_open;
    if (g_sql <= 0) open = 1;
    else if (db > g_noise_db + g_sql) { open = 1; D.hang = 0.3; }
    else if (db < g_noise_db + g_sql - 3.0) { D.hang -= dt; if (D.hang <= 0) open = 0; }
    if (open != g_sql_open) {
        g_sql_open = open;
        json_frame("{\"t\":\"event\",\"name\":\"squelch\",\"open\":%d}", open);
    }
    nco_crcf_mix_block_up(D.unshift, D.z, D.y, m);
    const float att = 1.0f - expf(-1.0f / (0.002f * AUDIO_RATE));
    const float rel = expf(-1.0f / (0.5f * AUDIO_RATE));
    for (unsigned int i = 0; i < m; i++) {
        float s;
        if (D.mode == M_NFM) {
            freqdem_demodulate(D.fm, D.y[i], &s);
            s *= 0.3f;
        } else {
            float mag = cabsf(D.y[i]);
            if (mag > D.env) D.env += att * (mag - D.env);
            else D.env *= rel;
            float g = AGC_PEAK / (D.env > AGC_FLOOR ? D.env : AGC_FLOOR);
            if (D.mode == M_AM) {
                float e = mag * g;
                D.dc += 0.001f * (e - D.dc);
                s = (e - D.dc) * 2.0f;           // porteuse ~AGC_PEAK : modulation à 100 % = ±AGC_PEAK, x2
            } else {
                s = crealf(D.y[i]) * g;
            }
        }
        if (!open) s = 0;
        s = s > 1.0f ? 1.0f : s < -1.0f ? -1.0f : s;
        if (!g_audio) continue;                  // IQ seul (analyse) : pas de son
        D.out[D.nout++] = (int16_t)(s * 32000.0f);
        if (D.nout == AUDIO_BLOCK) {
            write_frame(FRAME_AUDIO, D.out, sizeof D.out, NULL, 0);
            D.nout = 0;
        }
    }
}

// ---------------------------------------------------------------- canaux de fond (1.7 lot MC2a, 1.8 lot MC2b)
// 1.8 : CANALISEUR PARTAGÉ par FFT (overlap-save, cahier des canaux § 18) : UNE FFT de N points (recouvrement de
// quart) sur la bande du SDR pour tous les canaux ; chaque canal prend M = N / D cases autour de sa fréquence,
// les pondère (filtre passe-bas à phase linéaire, retard d échantillons), fait une FFT inverse de M points : son
// signal à fs / D (≈ 62,5 kHz), recalé de la fraction de case restante, puis ramené à 48 kHz et démodulé comme
// avant (filtre de canal, AGC au choix : 0 arrêt, 1 lente, 2 comme l'écoute). Le coût par canal ne dépend plus de fs.
// CHAN_MAX borne la mémoire ; l'admission par la charge est faite par le module (cahier § 18).
#define CHAN_MAX 32
#define CHAN_FIXED_GAIN 4.0f
#define CHAN_RANGE 0.95                       // part de la bande où un canal reste propre (bords du filtre écartés)
#define FZ_LOW_MIN 48000.0                    // cadence du canal après le canaliseur : la plus basse >= 48 kHz
#define FZ_BIN_HZ 500.0                       // largeur d'une case de la grande FFT, au plus
static const char *CHAN_STATES[] = { "actif", "suspendu" };
typedef struct {
    int used, want, dirty, id, ready, suspended, resumed, started;
    double freq; int mode, bw, agc;
    long k0;                                   // case de la grande FFT la plus proche de la fréquence (signée)
    float complex *hd, *bins, *low;            // M pondérations (retard compris), M cases, M échantillons
    fftplan iplan;
    nco_crcf resid, shift, unshift; msresamp_crcf rs; firfilt_crcf lpf; freqdem fm;
    double center_shift, delay_s;
    float complex *y, *z; unsigned int cap;
    int16_t out[AUDIO_BLOCK]; unsigned int nout;
    uint64_t index;                            // échantillons à 48 kHz déjà rendus depuis l'ouverture
    double src0;                               // index virtuel (fs) du premier échantillon d'entrée de la chaîne
    float dc, env;
    int clip; uint64_t lost_seen;
} chan_t;
static chan_t g_chans[CHAN_MAX];
static volatile int g_chan_count = 0;          // canaux demandés (lu par la boucle principale sans verrou)

static struct {                                // canaliseur partagé (fil principal seulement)
    int ready; unsigned int N, S, D, M, d, fill;
    double fs, low;                            // cadence d'entrée, cadence d'un canal (fs / D)
    float complex *buf, *spec; fftplan plan;
    float *h;                                  // filtre en fréquence sur les M cases (ordre de la FFT : 0, 1 … -1)
    uint64_t pos0;                             // index (anneau, sans g_skew) de buf[0]
    uint64_t blocks;
} FZ;

// 1.9 : spectres de plusieurs blocs gardés pour un seul tour des fils de calcul (environ 12 ms de signal).
#define FZ_BATCH_MAX 16
#define FZ_BATCH_S 0.012
static struct {
    int cap, n;
    float complex *spec[FZ_BATCH_MAX];
    uint64_t blocks[FZ_BATCH_MAX], pos0[FZ_BATCH_MAX];
} FB;

static void fz_free(void) {
    if (!FZ.ready) return;
    fft_destroy_plan(FZ.plan); free(FZ.buf); free(FZ.spec); free(FZ.h);
    for (int j = 0; j < FB.cap; j++) free(FB.spec[j]);
    memset(&FB, 0, sizeof FB);
    memset(&FZ, 0, sizeof FZ);
}

static void fz_build(uint64_t at) {
    /* Tailles d'après fs : D puissance de 2 la plus grande avec fs / D >= 48 kHz, N puissance de 2 avec une case
       <= 500 Hz et M = N / D >= 128 ; recouvrement d'un quart (S = 3 N / 4), retard d = (N - S) / 2 (le noyau du
       filtre, environ 14 D échantillons, tient dans N - S). */
    fz_free();
    unsigned int D = 1;
    while (g_fs / (2.0 * D) >= FZ_LOW_MIN) D *= 2;
    unsigned int N = 1024;
    while (g_fs / N > FZ_BIN_HZ || N / D < 128) N *= 2;
    FZ.N = N; FZ.S = N / 4 * 3; FZ.D = D; FZ.M = N / D; FZ.d = (N - FZ.S) / 2;
    FZ.fs = g_fs; FZ.low = g_fs / D;
    FZ.buf = calloc(N, sizeof(float complex)); FZ.spec = malloc(sizeof(float complex) * N);
    FZ.plan = fft_create_plan(N, FZ.buf, FZ.spec, LIQUID_FFT_FORWARD, 0);
    // filtre : plat jusqu'à 0,34 × cadence du canal, cosinus surélevé jusqu'à 0,48 (≈ 21 et 30 kHz à 62,5 kHz)
    FZ.h = malloc(sizeof(float) * FZ.M);
    for (unsigned int r = 0; r < FZ.M; r++) {
        double rel = (r < FZ.M / 2 ? (double)r : (double)r - FZ.M) / FZ.M;      // en part de la cadence du canal
        double a = fabs(rel), lo = 0.34, hi = 0.48;
        FZ.h[r] = a <= lo ? 1.0f : a >= hi ? 0.0f : (float)(0.5 + 0.5 * cos(M_PI * (a - lo) / (hi - lo)));
    }
    FZ.fill = N - FZ.S;                        // la première moitié = zéros (passé inconnu)
    FZ.pos0 = at - (N - FZ.S);
    FZ.blocks = 0;
    int cap = (int)floor(FZ_BATCH_S * g_fs / FZ.S);
    FB.cap = cap < 1 ? 1 : cap > FZ_BATCH_MAX ? FZ_BATCH_MAX : cap;
    for (int j = 0; j < FB.cap; j++) FB.spec[j] = malloc(sizeof(float complex) * N);
    FB.n = 0;
    FZ.ready = 1;
}

static void chan_event(const chan_t *c, const char *state, const char *reason) {
    json_frame("{\"t\":\"event\",\"name\":\"chan\",\"id\":%d,\"state\":\"%s\",\"reason\":\"%s\",\"freq\":%.0f}",
               c->id, state, reason, c->freq);
}

static void chan_free(chan_t *c) {
    if (!c->ready) return;
    fft_destroy_plan(c->iplan); free(c->hd); free(c->bins); free(c->low);
    nco_crcf_destroy(c->resid); nco_crcf_destroy(c->shift); nco_crcf_destroy(c->unshift);
    msresamp_crcf_destroy(c->rs); firfilt_crcf_destroy(c->lpf); freqdem_destroy(c->fm);
    c->ready = 0;
}

static void chan_release(chan_t *c) {
    chan_free(c);
    free(c->y); free(c->z);
    memset(c, 0, sizeof *c);
}

static int chan_in_range(double freq) { return fabs(freq - g_freq) <= g_fs / 2 * CHAN_RANGE; }

static void chan_build(chan_t *c) {
    /* Fil principal : chaîne refaite (ouverture, réglage changé, centre du SDR déplacé) ; elle démarre au
       prochain bloc du canaliseur (started = 0). */
    chan_free(c);
    c->dirty = 0;
    if (!chan_in_range(c->freq)) {
        if (!c->suspended) { c->suspended = 1; chan_event(c, CHAN_STATES[1], "hors_plage"); }
        return;
    }
    if (c->suspended) { c->suspended = 0; c->resumed = 1; chan_event(c, CHAN_STATES[0], ""); }
    double tone = c->mode == M_CW ? CW_TONE_HZ : 0.0;
    double off = c->freq - g_freq - tone;
    const unsigned int N = FZ.N, M = FZ.M;
    c->k0 = lround(off * N / FZ.fs);
    double resid = off - (double)c->k0 * FZ.fs / N;            // reste (moins d'une demi-case) : NCO à fs / D
    c->hd = malloc(sizeof(float complex) * M); c->bins = malloc(sizeof(float complex) * M);
    c->low = malloc(sizeof(float complex) * M);
    for (unsigned int r = 0; r < M; r++) {
        long rel = r < M / 2 ? (long)r : (long)r - (long)M;
        long k = c->k0 + rel;
        // retard d (échantillons à fs) : facteur exp(-j 2π k d / N), calculé sur des entiers (k d mod N)
        long kd = ((k % (long)N) + (long)N) % (long)N * (long)FZ.d % (long)N;
        c->hd[r] = FZ.h[r] * cexpf(-I * (float)(2.0 * M_PI * (double)kd / N)) / (float)N;
    }
    c->iplan = fft_create_plan(M, c->bins, c->low, LIQUID_FFT_BACKWARD, 0);
    c->resid = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(c->resid, (float)(2.0 * M_PI * resid / FZ.low));
    c->rs = msresamp_crcf_create((float)(AUDIO_RATE / FZ.low), 60.0f);
    double lo, hi;
    switch (c->mode) {
    case M_USB: lo = 100; hi = c->bw; break;            // décodeurs : bas du canal gardé (FT8 commence à 200 Hz)
    case M_LSB: lo = -c->bw; hi = -100; break;
    case M_CW:  lo = CW_TONE_HZ - c->bw / 2.0; hi = CW_TONE_HZ + c->bw / 2.0; break;
    default:    lo = -c->bw / 2.0; hi = c->bw / 2.0; break;
    }
    c->center_shift = (lo + hi) / 2.0;
    float fc = (float)((hi - lo) / 2.0 / AUDIO_RATE);
    c->lpf = firfilt_crcf_create_kaiser(129, fc < 0.49f ? fc : 0.49f, 60.0f, 0.0f);
    c->shift = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(c->shift, (float)(2.0 * M_PI * c->center_shift / AUDIO_RATE));
    c->unshift = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(c->unshift, (float)(2.0 * M_PI * c->center_shift / AUDIO_RATE));
    c->fm = freqdem_create((float)(c->bw / 2.0 / AUDIO_RATE));
    // retard après le canaliseur : rééchantillonneur (sortie) + filtre de canal (129 coefficients) ; le retard d du
    // canaliseur est compté dans src0 (chan_block)
    c->delay_s = (msresamp_crcf_get_delay(c->rs) + 64.0) / AUDIO_RATE;
    c->nout = 0; c->dc = 0; c->env = 0; c->started = 0;
    c->ready = 1;
}

static void chan_emit(chan_t *c) {
    /* 960 échantillons prêts : trame de type 5 (heure du PREMIER échantillon à l'antenne). */
    double first_in = c->src0 + (double)(c->index) * g_fs / AUDIO_RATE;          // index virtuel d'entrée
    double utc = utc_origin() + first_in * 1e9 / g_fs - c->delay_s * 1e9;
    uint32_t flags = 0;
    if (c->resumed) { flags |= 2u | 16u; c->resumed = 0; }                          // gap + resumed
    if (g_lost_events != c->lost_seen) { flags |= 2u; c->lost_seen = g_lost_events; }
    if (g_overload) flags |= 4u;
    if (c->clip) { flags |= 8u; c->clip = 0; }
    struct { uint32_t id, flags; uint64_t index; int64_t utc_ns; double freq; } __attribute__((packed)) h =
        { (uint32_t)c->id, flags, c->index, (int64_t)utc, c->freq };
    write_frame(FRAME_CHAN, &h, sizeof h, c->out, sizeof c->out);
    c->index += AUDIO_BLOCK;
    c->nout = 0;
}

static void chan_block(chan_t *c, const float complex *spec, uint64_t blocks, uint64_t pos0) {
    /* Un bloc du canaliseur (spectre `spec`, numéro `blocks`, début `pos0`) : S / D échantillons à fs / D, puis
       48 kHz et démodulation. */
    const unsigned int N = FZ.N, M = FZ.M, keep = FZ.S / FZ.D, skip = M - keep;
    if (!c->started) {
        // premier échantillon gardé = buf[N - S], retardé de d : index d'entrée pos0 + N - S - d
        pthread_mutex_lock(&g_lock);
        c->src0 = (double)((int64_t)(pos0 + (N - FZ.S)) - (int64_t)FZ.d + (int64_t)g_skew) - (double)c->index * g_fs / AUDIO_RATE;
        pthread_mutex_unlock(&g_lock);
        c->started = 1;
    }
    for (unsigned int r = 0; r < M; r++) {
        long k = c->k0 + (r < M / 2 ? (long)r : (long)r - (long)M);
        k = ((k % (long)N) + (long)N) % (long)N;
        c->bins[r] = spec[k] * c->hd[r];
    }
    fft_execute(c->iplan);
    // décalage de k0 cases : phase exp(-j 2π k0 pos / N) du début du bloc (pos = blocks × S, entiers)
    long ph = ((c->k0 % (long)N) + (long)N) % (long)N * (long)((blocks * FZ.S) % N) % (long)N;
    float complex rot = cexpf(-I * (float)(2.0 * M_PI * (double)ph / N));
    float complex *x = c->low + skip;
    for (unsigned int i = 0; i < keep; i++) x[i] *= rot;
    nco_crcf_mix_block_down(c->resid, x, x, keep);
    unsigned int need = keep * 2 + 64;
    if (c->cap < need) {
        free(c->y); free(c->z);
        c->y = malloc(sizeof(float complex) * need); c->z = malloc(sizeof(float complex) * need); c->cap = need;
    }
    unsigned int m = 0;
    msresamp_crcf_execute(c->rs, x, keep, c->y, &m);
    if (!m) return;
    nco_crcf_mix_block_down(c->shift, c->y, c->z, m);
    firfilt_crcf_execute_block(c->lpf, c->z, m, c->z);
    nco_crcf_mix_block_up(c->unshift, c->z, c->y, m);
    const float att = 1.0f - expf(-1.0f / ((c->agc == 1 ? 0.05f : 0.002f) * AUDIO_RATE));
    const float rel = expf(-1.0f / ((c->agc == 1 ? 3.0f : 0.5f) * AUDIO_RATE));
    for (unsigned int i = 0; i < m; i++) {
        float s;
        if (c->mode == M_NFM) {
            freqdem_demodulate(c->fm, c->y[i], &s);
            s *= 0.3f;
        } else {
            float mag = cabsf(c->y[i]), g = CHAN_FIXED_GAIN;
            if (c->agc) {
                if (mag > c->env) c->env += att * (mag - c->env);
                else c->env *= rel;
                g = AGC_PEAK / (c->env > AGC_FLOOR ? c->env : AGC_FLOOR);
            }
            if (c->mode == M_AM) {
                float e = mag * g;
                c->dc += 0.001f * (e - c->dc);
                s = (e - c->dc) * 2.0f;
            } else {
                s = crealf(c->y[i]) * g;
            }
        }
        if (s > 1.0f || s < -1.0f) { c->clip = 1; s = s > 1.0f ? 1.0f : -1.0f; }
        c->out[c->nout++] = (int16_t)(s * 32000.0f);
        if (c->nout == AUDIO_BLOCK) chan_emit(c);
    }
}

// 1.9 (lot MC2b-2, cahier des canaux § 21) : la partie propre à chaque canal (chan_block) est répartie entre le
// fil principal et des fils de calcul. Chaque bloc du canaliseur est un « tour » : le fil principal fait la grande
// FFT, publie la liste des canaux, en traite lui-même et attend que TOUS soient faits avant le bloc suivant (ordre
// des trames gardé dans chaque canal ; le spectre FZ.spec n'est que lu pendant le tour). Un canal n'est jamais
// traité par deux fils à la fois. Moins de deux canaux : rien n'est réparti.
// Répartir COÛTE : sur un i3-N300, 16 canaux = 53 % d'un cœur dans le fil principal seul, 94 % répartis sur 5 fils
// (cahier § 21) ; réparti, sdr-core dépasserait vite [sdr] max_cpu_pct et le module se briderait. Par défaut
// (--chan-threads 1) : JAMAIS de répartition, comme 1.8. --chan-threads 0 : la répartition se met en marche quand
// le fil principal approche de la saturation (SPREAD_ON de son cœur, mesuré chaque seconde) et s'arrête quand toute
// la charge de sdr-core redescend sous SPREAD_OFF ; --chan-threads N (2 à 5) : toujours, avec N - 1 fils de calcul.
// Ces deux réglages servent aux mesures (Raspberry Pi) : le module ne les passe pas.
#define CHAN_THREADS_MAX 4
#define SPREAD_ON 0.85
#define SPREAD_OFF 0.60
static int g_chan_threads = 1;                 // --chan-threads : 1 = fil principal seul (défaut), 0 = selon la charge
static int g_spread = 0;                       // répartition en marche (fil principal seulement)
static struct {
    int n, started; pthread_t th[CHAN_THREADS_MAX];
    pthread_mutex_t m; pthread_cond_t go, done;
    uint64_t gen; int next, left, count; int list[CHAN_MAX];
} CP = { .m = PTHREAD_MUTEX_INITIALIZER, .go = PTHREAD_COND_INITIALIZER, .done = PTHREAD_COND_INITIALIZER };

static void chan_block(chan_t *c, const float complex *spec, uint64_t blocks, uint64_t pos0);

static void chan_batch(chan_t *c) {
    /* Les blocs gardés, dans l'ordre, pour UN canal (un seul fil à la fois). */
    for (int j = 0; j < FB.n; j++) chan_block(c, FB.spec[j], FB.blocks[j], FB.pos0[j]);
}

static void cp_drain(void) {
    /* CP.m tenu : prend des canaux du tour en cours jusqu'à épuisement. */
    while (CP.next < CP.count) {
        int i = CP.list[CP.next++];
        pthread_mutex_unlock(&CP.m);
        chan_batch(&g_chans[i]);
        pthread_mutex_lock(&CP.m);
        if (--CP.left == 0) pthread_cond_signal(&CP.done);
    }
}

static void *chan_worker(void *arg) {
    (void)arg;
    uint64_t seen = 0;
    pthread_mutex_lock(&CP.m);
    for (;;) {
        while (CP.gen == seen) pthread_cond_wait(&CP.go, &CP.m);
        seen = CP.gen;
        cp_drain();
    }
    return NULL;
}

static int cp_threads_wanted(void) {
    if (g_chan_threads > 0) return g_chan_threads - 1 < CHAN_THREADS_MAX ? g_chan_threads - 1 : CHAN_THREADS_MAX;
    long cores = 1;
#ifdef _SC_NPROCESSORS_ONLN
    cores = sysconf(_SC_NPROCESSORS_ONLN);
#endif
    long n = cores - 1;                         // un cœur laissé au reste de la station
    return n < 0 ? 0 : n > CHAN_THREADS_MAX ? CHAN_THREADS_MAX : (int)n;
}

static void cp_start(void) {
    CP.started = 1;
    int want = cp_threads_wanted();
    for (int i = 0; i < want; i++) {
        if (pthread_create(&CP.th[CP.n], NULL, chan_worker, NULL) != 0) break;
        CP.n++;
    }
}

static void chans_run_batch(void) {
    /* Un tour : chaque canal prêt traite les blocs gardés du canaliseur ; canaux répartis entre les fils. */
    int list[CHAN_MAX], count = 0;
    for (int i = 0; i < CHAN_MAX; i++) if (g_chans[i].used && g_chans[i].ready) list[count++] = i;
    if (count < 2 || CP.n == 0) {
        for (int k = 0; k < count; k++) chan_batch(&g_chans[list[k]]);
        FB.n = 0;
        return;
    }
    pthread_mutex_lock(&CP.m);
    memcpy(CP.list, list, sizeof(int) * count);
    CP.count = count; CP.next = 0; CP.left = count; CP.gen++;
    pthread_cond_broadcast(&CP.go);
    cp_drain();                                  // le fil principal en prend sa part
    while (CP.left > 0) pthread_cond_wait(&CP.done, &CP.m);
    pthread_mutex_unlock(&CP.m);
    FB.n = 0;
}

static int chans_batch_want(void) {
    /* Blocs gardés avant un tour : un seul sans répartition (comme 1.8), environ 12 ms avec. */
    if (g_chan_count < 2 || !(g_spread || g_chan_threads > 1) || g_chan_threads == 1) return 1;
    if (!CP.started) cp_start();
    return CP.n > 0 ? FB.cap : 1;
}

static double cpu_s(clockid_t id) { struct timespec t; clock_gettime(id, &t); return t.tv_sec + t.tv_nsec / 1e9; }

static void spread_update(double dt) {
    /* Chaque seconde (fil principal) : part du cœur prise par le fil principal et par tout sdr-core. */
    static double main0 = -1, all0 = -1;
    double m = cpu_s(CLOCK_THREAD_CPUTIME_ID), a = cpu_s(CLOCK_PROCESS_CPUTIME_ID);
    if (main0 >= 0 && dt > 0 && g_chan_threads == 0) {
        double main_load = (m - main0) / dt, all_load = (a - all0) / dt;
        if (!g_spread && main_load >= SPREAD_ON && g_chan_count >= 2) g_spread = 1;
        else if (g_spread && (all_load < SPREAD_OFF || g_chan_count < 2)) g_spread = 0;
    }
    main0 = m; all0 = a;
}

static void chans_step(const float complex *raw, unsigned int n, uint64_t at) {
    /* Fil principal, pour chaque bloc lu : ouvertures, fermetures et réglages en attente, puis canaliseur. */
    if (!FZ.ready || FZ.fs != g_fs) fz_build(at);
    pthread_mutex_lock(&g_dlock);
    for (int i = 0; i < CHAN_MAX; i++) {
        chan_t *c = &g_chans[i];
        if (c->used && !c->want) { chan_release(c); continue; }       // fermeture demandée
        if (c->used && c->dirty) chan_build(c);
    }
    pthread_mutex_unlock(&g_dlock);
    unsigned int done = 0;
    while (done < n) {
        unsigned int take = FZ.N - FZ.fill;
        if (take > n - done) take = n - done;
        memcpy(FZ.buf + FZ.fill, raw + done, sizeof(float complex) * take);
        FZ.fill += take; done += take;
        if (FZ.fill < FZ.N) break;
        fft_execute(FZ.plan);                                            // buf -> spec (buf intact)
        memcpy(FB.spec[FB.n], FZ.spec, sizeof(float complex) * FZ.N);
        FB.blocks[FB.n] = FZ.blocks; FB.pos0[FB.n] = FZ.pos0; FB.n++;
        if (FB.n >= chans_batch_want() || FB.n >= FB.cap) chans_run_batch();
        memmove(FZ.buf, FZ.buf + FZ.S, sizeof(float complex) * (FZ.N - FZ.S));
        FZ.fill = FZ.N - FZ.S;
        FZ.pos0 += FZ.S;
        FZ.blocks++;
    }
}

static int g_chan_slots(void) {
    for (int i = 0; i < CHAN_MAX; i++) if (g_chans[i].used) return 1;
    return 0;
}

static void chans_idle(void) {
    /* Aucun canal : fermetures en attente faites, canaliseur libéré. */
    pthread_mutex_lock(&g_dlock);
    for (int i = 0; i < CHAN_MAX; i++) if (g_chans[i].used && !g_chans[i].want) chan_release(&g_chans[i]);
    pthread_mutex_unlock(&g_dlock);
    fz_free();
}

static void chan_command(const char *line) {
    /* Fil des commandes : « chan open ID HZ MODE BW AGC » ou « chan close ID ». */
    int id, bw, agc; double hz; char mode[8];
    pthread_mutex_lock(&g_dlock);
    if (sscanf(line, "chan open %d %lf %7s %d %d", &id, &hz, mode, &bw, &agc) == 5) {
        int m = mode_of(mode);
        if (id < 1 || id > 1000000 || m < 0 || bw < 100 || bw > 15000 || agc < 0 || agc > 2 || hz < 1e3 || hz > 2e9) {
            pthread_mutex_unlock(&g_dlock);
            json_frame("{\"t\":\"event\",\"name\":\"chan\",\"id\":%d,\"state\":\"refuse\",\"reason\":\"mode\",\"freq\":%.0f}", id, hz);
            return;
        }
        chan_t *c = NULL;
        for (int i = 0; i < CHAN_MAX && !c; i++) if (g_chans[i].used && g_chans[i].id == id) c = &g_chans[i];
        for (int i = 0; i < CHAN_MAX && !c; i++) if (!g_chans[i].used) { c = &g_chans[i]; memset(c, 0, sizeof *c); }
        if (!c) {
            pthread_mutex_unlock(&g_dlock);
            json_frame("{\"t\":\"event\",\"name\":\"chan\",\"id\":%d,\"state\":\"refuse\",\"reason\":\"charge\",\"freq\":%.0f}", id, hz);
            return;
        }
        int was = c->used;
        c->used = 1; c->want = 1; c->id = id; c->freq = hz; c->mode = m; c->bw = bw; c->agc = agc; c->dirty = 1;
        if (!was) { c->lost_seen = g_lost_events; g_chan_count++; }
        pthread_mutex_unlock(&g_dlock);
        if (!was) json_frame("{\"t\":\"event\",\"name\":\"chan\",\"id\":%d,\"state\":\"ouvert\",\"reason\":\"\",\"freq\":%.0f}", id, hz);
        return;
    }
    if (sscanf(line, "chan close %d", &id) == 1) {
        for (int i = 0; i < CHAN_MAX; i++)
            if (g_chans[i].used && g_chans[i].id == id && g_chans[i].want) { g_chans[i].want = 0; g_chan_count--; }
        pthread_mutex_unlock(&g_dlock);
        json_frame("{\"t\":\"event\",\"name\":\"chan\",\"id\":%d,\"state\":\"ferme\",\"reason\":\"\",\"freq\":0}", id);
        return;
    }
    pthread_mutex_unlock(&g_dlock);
    json_frame("{\"t\":\"event\",\"name\":\"refused\",\"detail\":\"chan : open ID HZ MODE BW AGC, close ID\"}");
}

static void chans_retune(void) {
    /* Centre du SDR déplacé (fil des commandes, sous g_dlock) : chaque canal se refait, ou se suspend hors bande. */
    for (int i = 0; i < CHAN_MAX; i++) if (g_chans[i].used) g_chans[i].dirty = 1;
}

// ---------------------------------------------------------------- SDRplay
#ifndef SDR_NO_SDRPLAY
static sdrplay_api_DeviceT g_devs[8];
static sdrplay_api_DeviceT *g_dev = NULL;
static sdrplay_api_DeviceParamsT *g_params = NULL;
static unsigned int g_next_first = 0;
static int g_have_first = 0;

static void stream_cb(short *xi, short *xq, sdrplay_api_StreamCbParamsT *p, unsigned int n, unsigned int reset, void *ctx) {
    (void)reset; (void)ctx;
    if (g_have_first && p->firstSampleNum != g_next_first) {
        g_gaps++;
        unsigned int lost = p->firstSampleNum - g_next_first;          // modulo 2^32 : trou annoncé par l'API
        pthread_mutex_lock(&g_lock);
        if (lost < (unsigned int)g_fs) g_skew += lost;                 // au-delà d'une seconde : valeur douteuse
        g_lost_events++;
        pthread_mutex_unlock(&g_lock);
    }
    g_next_first = p->firstSampleNum + n; g_have_first = 1;
    ring_push(xi, xq, n);
}

static void event_cb(sdrplay_api_EventT id, sdrplay_api_TunerSelectT tuner, sdrplay_api_EventParamsT *p, void *ctx) {
    (void)ctx;
    if (id == sdrplay_api_GainChange) {
        g_gr_now = (int)p->gainParams.gRdB;
        g_gain_db = p->gainParams.currGain;
    } else if (id == sdrplay_api_PowerOverloadChange && g_dev) {
        g_overload = p->powerOverloadParams.powerOverloadChangeType == sdrplay_api_Overload_Detected;
        sdrplay_api_Update(g_dev->dev, tuner, sdrplay_api_Update_Ctrl_OverloadMsgAck, sdrplay_api_Update_Ext1_None);
        json_frame("{\"t\":\"event\",\"name\":\"overload\",\"on\":%d}", g_overload);
    } else if (id == sdrplay_api_DeviceRemoved) {
        json_frame("{\"t\":\"error\",\"code\":\"removed\",\"detail\":\"SDR débranché\"}");
        g_stop = 1;
        pthread_cond_broadcast(&g_cond);
    }
}

static int api_list(int *first, float *ver) {
    /* SDR SDRplay LIBRES (le service du fabricant ne propose pas ceux qu'une autre application tient). 0 = service
       injoignable. */
    if (sdrplay_api_Open() != sdrplay_api_Success) return 0;
    sdrplay_api_ApiVersion(ver);
    sdrplay_api_LockDeviceApi();
    unsigned int n = 0;
    sdrplay_api_GetDevices(g_devs, &n, 8);
    sdrplay_api_UnlockDeviceApi();
    for (unsigned int i = 0; i < n; i++) {
        printf("%s{\"serial\":\"%s\",\"hw\":%u,\"driver\":\"sdrplay\"}", *first ? "" : ",", g_devs[i].SerNo, g_devs[i].hwVer);
        *first = 0;
    }
    sdrplay_api_Close();
    return 1;
}

static void api_start(void) {
    float ver = 0;
    if (sdrplay_api_Open() != sdrplay_api_Success) fatal(4, "service", "service SDRplay injoignable (sdrplay.service)");
    sdrplay_api_ApiVersion(&ver);
    sdrplay_api_LockDeviceApi();
    unsigned int n = 0;
    sdrplay_api_GetDevices(g_devs, &n, 8);
    for (unsigned int i = 0; i < n; i++)
        if (!strcmp(g_devs[i].SerNo, g_serial)) g_dev = &g_devs[i];
    if (!g_dev) { sdrplay_api_UnlockDeviceApi(); sdrplay_api_Close(); fatal(3, "absent", g_serial); }
    if (sdrplay_api_SelectDevice(g_dev) != sdrplay_api_Success) {
        sdrplay_api_UnlockDeviceApi(); sdrplay_api_Close(); fatal(3, "busy", g_serial);
    }
    sdrplay_api_UnlockDeviceApi();
    sdrplay_api_GetDeviceParams(g_dev->dev, &g_params);
    g_params->devParams->fsFreq.fsHz = g_fs * g_decim;
    sdrplay_api_RxChannelParamsT *ch = g_params->rxChannelA;
    if (g_decim > 1) {                                  // décimation matérielle : flux à g_fs
        ch->ctrlParams.decimation.enable = 1;
        ch->ctrlParams.decimation.decimationFactor = (unsigned char)g_decim;
        ch->ctrlParams.decimation.wideBandSignal = 0;
    }
    ch->tunerParams.rfFreq.rfHz = g_freq;
    ch->tunerParams.bwType = (sdrplay_api_Bw_MHzT)g_bw;
    ch->tunerParams.ifType = sdrplay_api_IF_Zero;
    ch->tunerParams.gain.gRdB = g_gr;
    ch->tunerParams.gain.LNAstate = (unsigned char)g_lna;
    ch->ctrlParams.agc.enable = g_agc ? sdrplay_api_AGC_50HZ : sdrplay_api_AGC_DISABLE;
    ch->ctrlParams.agc.setPoint_dBfs = AGC_SETPOINT_DBFS;
    if (g_dev->hwVer == SDRPLAY_RSP2_ID)
        ch->rsp2TunerParams.antennaSel = g_ant == 'B' ? sdrplay_api_Rsp2_ANTENNA_B : sdrplay_api_Rsp2_ANTENNA_A;
    sdrplay_api_CallbackFnsT cb = { stream_cb, NULL, event_cb };
    sdrplay_api_ErrT e = sdrplay_api_Init(g_dev->dev, &cb, NULL);
    if (e != sdrplay_api_Success) {
        sdrplay_api_ReleaseDevice(g_dev); sdrplay_api_Close();
        fatal(5, "init", sdrplay_api_GetErrorString(e));
    }
    json_frame("{\"t\":\"started\",\"serial\":\"%s\",\"hw\":%u,\"api\":%.2f,\"core\":\"%s\",\"decim\":%d,\"bw\":%d}",
               g_serial, g_dev->hwVer, ver, CORE_VERSION, g_decim, g_bw);
}

static void api_stop(void) {
    if (!g_dev) return;
    sdrplay_api_Uninit(g_dev->dev);
    sdrplay_api_ReleaseDevice(g_dev);
    sdrplay_api_Close();
    g_dev = NULL;
}

static void api_set_freq(double hz) {
    if (!g_dev) return;
    g_params->rxChannelA->tunerParams.rfFreq.rfHz = hz;
    sdrplay_api_Update(g_dev->dev, sdrplay_api_Tuner_A, sdrplay_api_Update_Tuner_Frf, sdrplay_api_Update_Ext1_None);
}

static void api_set_gain(int lna, int gr) {
    if (!g_dev) return;
    g_params->rxChannelA->tunerParams.gain.LNAstate = (unsigned char)lna;
    g_params->rxChannelA->tunerParams.gain.gRdB = gr;
    sdrplay_api_Update(g_dev->dev, sdrplay_api_Tuner_A, sdrplay_api_Update_Tuner_Gr, sdrplay_api_Update_Ext1_None);
}

static int api_set_ant(char ant) {
    if (!g_dev || g_dev->hwVer != SDRPLAY_RSP2_ID) return 0;
    g_params->rxChannelA->rsp2TunerParams.antennaSel = ant == 'B' ? sdrplay_api_Rsp2_ANTENNA_B : sdrplay_api_Rsp2_ANTENNA_A;
    return sdrplay_api_Update(g_dev->dev, sdrplay_api_Tuner_A, sdrplay_api_Update_Rsp2_AntennaControl,
                              sdrplay_api_Update_Ext1_None) == sdrplay_api_Success;
}

static void api_set_agc(int on) {
    if (!g_dev) return;
    g_params->rxChannelA->ctrlParams.agc.enable = on ? sdrplay_api_AGC_50HZ : sdrplay_api_AGC_DISABLE;
    g_params->rxChannelA->ctrlParams.agc.setPoint_dBfs = AGC_SETPOINT_DBFS;
    sdrplay_api_Update(g_dev->dev, sdrplay_api_Tuner_A, sdrplay_api_Update_Ctrl_Agc, sdrplay_api_Update_Ext1_None);
    if (!on) api_set_gain(g_lna, g_gr);                // AGC coupé : la réduction choisie s'applique de nouveau
}
#endif

// ---------------------------------------------------------------- RTL-SDR (étape 197)
#ifdef SDR_RTLSDR
#define RTL_BUF_BYTES (16 * 16384)       // 131 072 échantillons complexes par tampon
static rtlsdr_dev_t *g_rtl = NULL;
static pthread_t g_rtl_thread;
static int g_rtl_running = 0;

static void rtl_cb(unsigned char *buf, uint32_t len, void *ctx) {
    (void)ctx;
    static int16_t xi[RTL_BUF_BYTES / 2], xq[RTL_BUF_BYTES / 2];
    unsigned int n = len / 2, clip = 0;
    if (n > RTL_BUF_BYTES / 2) n = RTL_BUF_BYTES / 2;
    for (unsigned int i = 0; i < n; i++) {
        unsigned char a = buf[2 * i], b = buf[2 * i + 1];
        clip += (a == 0 || a == 255) + (b == 0 || b == 255);
        xi[i] = (int16_t)(((int)a - 128) * 256 + 128);       // 8 bits non signés -> pleine échelle int16
        xq[i] = (int16_t)(((int)b - 128) * 256 + 128);
    }
    int over = clip * 1000u > n * 2u;                         // plus d'un pour mille écrêté : CAN saturé
    if (over != g_overload) {
        g_overload = over;
        json_frame("{\"t\":\"event\",\"name\":\"overload\",\"on\":%d}", over);
    }
    ring_push(xi, xq, n);
}

static void *rtl_thread(void *arg) {
    (void)arg;
    int r = rtlsdr_read_async(g_rtl, rtl_cb, NULL, 0, RTL_BUF_BYTES);
    if (!g_stop) {                                            // sortie non demandée : clé débranchée
        json_frame("{\"t\":\"error\",\"code\":\"removed\",\"detail\":\"clé RTL-SDR débranchée (%d)\"}", r);
        g_stop = 1;
        pthread_cond_broadcast(&g_cond);
    }
    return NULL;
}

static void rtl_apply_gain(void) {
    /* AGC = gain automatique du tuner ; sinon gain manuel : LNA 0 (gain maximal) à 8 (minimal), comme le RSP. */
    if (!g_rtl) return;
    if (g_agc) {
        rtlsdr_set_tuner_gain_mode(g_rtl, 0);
    } else {
        int gains[64], n = rtlsdr_get_tuner_gains(g_rtl, NULL);
        if (n > 64) n = 64;
        if (n > 0) {
            rtlsdr_get_tuner_gains(g_rtl, gains);
            int k = (n - 1) * (8 - (g_lna > 8 ? 8 : g_lna)) / 8;
            rtlsdr_set_tuner_gain_mode(g_rtl, 1);
            rtlsdr_set_tuner_gain(g_rtl, gains[k]);
        }
    }
    g_gain_db = rtlsdr_get_tuner_gain(g_rtl) / 10.0;
}

static void rtl_list(int *first) {
    uint32_t n = rtlsdr_get_device_count();
    for (uint32_t i = 0; i < n; i++) {
        char m[256] = "", p[256] = "", s[256] = "";
        rtlsdr_get_device_usb_strings(i, m, p, s);
        for (char *c = s; *c; c++) if (*c == '"' || *c == '\\' || (unsigned char)*c < 32) *c = '?';
        for (char *c = p; *c; c++) if (*c == '"' || *c == '\\' || (unsigned char)*c < 32) *c = '?';
        printf("%s{\"serial\":\"%s\",\"hw\":0,\"driver\":\"rtlsdr\",\"product\":\"%s\"}", *first ? "" : ",", s, p);
        *first = 0;
    }
}

static void rtl_start(void) {
    uint32_t n = rtlsdr_get_device_count();
    int idx = -1, matches = 0, unreadable = 0;
    for (uint32_t i = 0; i < n; i++) {
        char m[256] = "", p[256] = "", s[256] = "";
        if (rtlsdr_get_device_usb_strings(i, m, p, s) != 0) { unreadable++; continue; }   // droits USB insuffisants
        if (!strcmp(s, g_serial)) { idx = (int)i; matches++; }
    }
    if (!matches && unreadable) fatal(3, "access", "clé RTL-SDR illisible par le compte de la station : droits USB (règle udev de l'installation)");
    if (!matches) fatal(3, "absent", g_serial);
    if (matches > 1) fatal(3, "duplicate", "numéro de série en double : clé impossible à désigner");
    if (rtlsdr_open(&g_rtl, (uint32_t)idx) < 0) { g_rtl = NULL; fatal(3, "busy", g_serial); }
    if (rtlsdr_set_sample_rate(g_rtl, (uint32_t)g_fs) < 0) { rtlsdr_close(g_rtl); g_rtl = NULL; fatal(5, "init", "fréquence d'échantillonnage refusée"); }
    rtlsdr_set_center_freq(g_rtl, (uint32_t)g_freq);
    rtlsdr_set_tuner_bandwidth(g_rtl, 0);                      // largeur automatique
    rtl_apply_gain();
    rtlsdr_reset_buffer(g_rtl);
    g_rtl_running = pthread_create(&g_rtl_thread, NULL, rtl_thread, NULL) == 0;
    json_frame("{\"t\":\"started\",\"serial\":\"%s\",\"hw\":%d,\"api\":null,\"driver\":\"rtlsdr\",\"core\":\"%s\"}",
               g_serial, (int)rtlsdr_get_tuner_type(g_rtl), CORE_VERSION);
}

static void rtl_stop(void) {
    if (!g_rtl) return;
    rtlsdr_cancel_async(g_rtl);
    if (g_rtl_running) pthread_join(g_rtl_thread, NULL);
    rtlsdr_close(g_rtl);
    g_rtl = NULL;
}
#endif

// ---------------------------------------------------------------- aiguillage vers le pilote choisi (--driver)
static void drv_set_freq(double hz) {
#ifndef SDR_NO_SDRPLAY
    if (g_driver == 0) api_set_freq(hz);
#endif
#ifdef SDR_RTLSDR
    if (g_driver == 1 && g_rtl) { rtlsdr_set_center_freq(g_rtl, (uint32_t)hz); }
#endif
    (void)hz;
}

static void drv_set_gain(int lna, int gr) {
#ifndef SDR_NO_SDRPLAY
    if (g_driver == 0) api_set_gain(lna, gr);
#endif
#ifdef SDR_RTLSDR
    if (g_driver == 1) rtl_apply_gain();
#endif
    (void)lna; (void)gr;
}

static int drv_set_ant(char ant) {
#ifndef SDR_NO_SDRPLAY
    if (g_driver == 0) return api_set_ant(ant);
#endif
    (void)ant;
    return 0;                                    // RTL-SDR, fichier : une seule entrée
}

static void mark(const char *what) {
    /* Repère d'un changement : index du dernier échantillon reçu (délai mesuré à partir de là). */
    pthread_mutex_lock(&g_lock);
    uint64_t at = g_head;
    pthread_mutex_unlock(&g_lock);
    json_frame("{\"t\":\"event\",\"name\":\"mark\",\"what\":\"%s\",\"at\":%llu}", what, (unsigned long long)at);
}

static void drv_set_agc(int on) {
#ifndef SDR_NO_SDRPLAY
    if (g_driver == 0) api_set_agc(on);
#endif
#ifdef SDR_RTLSDR
    if (g_driver == 1) rtl_apply_gain();
#endif
    (void)on;
}

// ---------------------------------------------------------------- source fichier (essais sans matériel)
static void *file_thread(void *arg) {
    (void)arg;
    FILE *f = fopen(g_iq_file, "rb");
    if (!f) { json_frame("{\"t\":\"error\",\"code\":\"file\",\"detail\":\"%s\"}", strerror(errno)); g_stop = 1; pthread_cond_broadcast(&g_cond); return NULL; }
    enum { CHUNK = 4096 };
    static int16_t raw[2 * CHUNK], xi[CHUNK], xq[CHUNK];
    double t0 = now_s(), sent = 0;
    while (!g_stop) {
        size_t n = fread(raw, 4, CHUNK, f);
        if (n == 0) { rewind(f); n = fread(raw, 4, CHUNK, f); if (n == 0) break; }
        for (size_t i = 0; i < n; i++) { xi[i] = raw[2 * i]; xq[i] = raw[2 * i + 1]; }
        ring_push(xi, xq, (unsigned int)n);
        sent += n;
        double ahead = sent / g_fs - (now_s() - t0);       // rythme réel : on attend sur l'horloge
        if (ahead > 0.002) { struct timespec ts = { (time_t)ahead, (long)((ahead - (time_t)ahead) * 1e9) }; nanosleep(&ts, NULL); }
    }
    fclose(f);
    return NULL;
}

// ---------------------------------------------------------------- vrai zoom du waterfall (1.5, étape 542)
// Avant 1.5, le zoom ne gardait qu'une partie de la FFT pleine largeur (une case tous les fs / fft Hz, 488 Hz à 2 MHz) :
// une station BLU n'avait que 5 cases. Désormais (zoom >= 2) la fenêtre est ramenée au centre (NCO), décimée par
// zoom / 2 (rééchantillonneur multi-étages de liquid-dsp), puis analysée par une FFT de 2048 à 8192 cases (la plus
// grande dont la durée tient dans deux lignes), recouvrement 50 % (au plus 16 FFT par ligne) ; la ligne montre la moitié centrale de la bande
// décimée (= fs / zoom, bords du filtre écartés). Finesse = fs / (zoom / 2 × taille) : ×16 à 2 MHz = 30 Hz, ×64 = 7,6 Hz.
static int zoom_ok(int z) {
    for (int v = 1; v <= ZOOM_MAX; v *= 2) if (z == v) return 1;
    return 0;
}
static struct {
    int zoom, dec, n;                   // zoom construit, décimation (zoom / 2), taille de la FFT
    double off, rate;                   // décalage et lignes/s pour lesquels la chaîne est construite
    nco_crcf nco; msresamp_crcf rs; fftplan plan;
    float complex *ring, *x, *y, *in, *out;
    float *win, *acc;
    unsigned int pos, filled, since, hop;   // anneau des échantillons décimés ; depuis la dernière FFT ; pas entre FFT
    int nacc;
    float norm;
} Z;
static int zoom_fft_size(int dec, double rate) {
    /* Plus grande FFT (2048 à 8192) dont la durée (taille × dec / fs) tient dans deux lignes. */
    int n = ZFFT_MAX;
    while (n > 2048 && (double)n * dec / g_fs > 2.0 / rate) n /= 2;
    return n;
}
static void zoom_free(void) {
    if (Z.nco) nco_crcf_destroy(Z.nco);
    if (Z.rs) msresamp_crcf_destroy(Z.rs);
    if (Z.plan) fft_destroy_plan(Z.plan);
    Z.nco = NULL; Z.rs = NULL; Z.plan = NULL; Z.zoom = 0;
}
static void zoom_build(int zoom, double off, double rate, int block) {
    /* (Re)construit la chaîne pour ce zoom, ce décalage et ce rythme de lignes ; tampons alloués une fois. */
    zoom_free();
    if (!Z.ring) {
        Z.ring = malloc(sizeof(float complex) * ZFFT_MAX); Z.in = malloc(sizeof(float complex) * ZFFT_MAX);
        Z.out = malloc(sizeof(float complex) * ZFFT_MAX); Z.win = malloc(sizeof(float) * ZFFT_MAX);
        Z.acc = calloc(ZFFT_MAX, sizeof(float));
    }
    free(Z.x); free(Z.y);
    Z.x = malloc(sizeof(float complex) * block);
    Z.y = malloc(sizeof(float complex) * (block + 64));
    Z.zoom = zoom; Z.off = off; Z.rate = rate; Z.dec = zoom / 2;
    Z.n = zoom_fft_size(Z.dec, rate);
    unsigned int per_line = (unsigned int)(g_fs / Z.dec / rate);      // échantillons décimés par ligne
    Z.hop = (unsigned int)Z.n / 2;                                    // recouvrement 50 %, au plus 16 FFT par ligne
    if (per_line / 16 > Z.hop) Z.hop = per_line / 16;
    Z.nco = nco_crcf_create(LIQUID_NCO);
    nco_crcf_set_frequency(Z.nco, (float)(2.0 * M_PI * off / g_fs));
    if (Z.dec > 1) Z.rs = msresamp_crcf_create(1.0f / (float)Z.dec, 60.0f);
    Z.plan = fft_create_plan((unsigned int)Z.n, Z.in, Z.out, LIQUID_FFT_FORWARD, 0);
    double wsum = 0;
    for (int i = 0; i < Z.n; i++) { Z.win[i] = 0.5f - 0.5f * cosf(2.0f * (float)M_PI * i / (Z.n - 1)); wsum += Z.win[i]; }
    Z.norm = (float)(1.0 / (wsum * wsum));                     // échantillons déjà ramenés à la pleine échelle 1
    memset(Z.acc, 0, sizeof(float) * ZFFT_MAX);
    Z.pos = 0; Z.filled = 0; Z.since = 0; Z.nacc = 0;
}
static void zoom_fft(void) {
    /* FFT des Z.n derniers échantillons décimés (fenêtre de Hann), puissance ajoutée à Z.acc. */
    for (int i = 0; i < Z.n; i++) {
        unsigned int k = (Z.pos + ZFFT_MAX - (unsigned int)Z.n + (unsigned int)i) % ZFFT_MAX;
        Z.in[i] = Z.ring[k] * Z.win[i];
    }
    fft_execute(Z.plan);
    for (int i = 0; i < Z.n; i++) Z.acc[i] += crealf(Z.out[i]) * crealf(Z.out[i]) + cimagf(Z.out[i]) * cimagf(Z.out[i]);
    Z.nacc++;
    Z.since = 0;
}
static void zoom_feed(const float complex *raw, unsigned int n) {
    /* Un bloc d'échantillons pleine largeur (pleine échelle 1) : décalé, décimé, rangé ; FFT tous les Z.n / 2. */
    nco_crcf_mix_block_down(Z.nco, (float complex *)raw, Z.x, n);
    unsigned int m = n;
    const float complex *src = Z.x;
    if (Z.rs) { msresamp_crcf_execute(Z.rs, Z.x, n, Z.y, &m); src = Z.y; }
    for (unsigned int i = 0; i < m; i++) {
        Z.ring[Z.pos] = src[i];
        Z.pos = (Z.pos + 1) % ZFFT_MAX;
        if (Z.filled < (unsigned int)Z.n) Z.filled++;
        if (++Z.since >= Z.hop && Z.filled >= (unsigned int)Z.n) zoom_fft();
    }
}
static void zoom_line(uint8_t *line, int bins) {
    /* Ligne du waterfall : moitié centrale de la bande décimée (fs / zoom), max par groupe de cases. */
    if (Z.nacc == 0 && Z.filled >= (unsigned int)Z.n) zoom_fft();      // ligne plus rapide qu'une FFT : la dernière
    const int N = Z.n, shown = N / 2;
    const long start = N / 2 - shown / 2;
    for (int b = 0; b < bins; b++) {
        long c0 = start + (long)b * shown / bins, c1 = start + (long)(b + 1) * shown / bins;
        if (c1 <= c0) c1 = c0 + 1;
        float best = 0;
        for (long c = c0; c < c1; c++) {
            int k = (int)((c + N / 2) % N);
            if (Z.acc[k] > best) best = Z.acc[k];
        }
        float db = Z.nacc ? 10.0f * log10f(best / Z.nacc * Z.norm + 1e-30f) : DB_MIN;
        float q = (db - DB_MIN) / DB_STEP;
        line[b] = q <= 0 ? 0 : q >= 255 ? 255 : (uint8_t)(q + 0.5f);
    }
    memset(Z.acc, 0, sizeof(float) * (size_t)N);
    Z.nacc = 0;
}

// ---------------------------------------------------------------- noise blanker (1.6, étape 544)
// Impulsions brèves et larges (clôture électrique, allumage d'un moteur) : la puissance d'un échantillon dépasse de
// NB_K fois la moyenne glissante (~20 ms) -> l'impulsion est effacée (zéro), avec NB_ADV_S avant et NB_HANG_S après.
// La moyenne suit la puissance ÉCRÊTÉE au seuil (une impulsion ne la fait pas monter). Au-delà de NB_RUN_MAX_S
// d'effacement continu, ce n'est plus une impulsion (un signal arrive) : le NB lâche et la moyenne se recale.
// Il agit sur les COPIES du waterfall, du zoom et de l'écoute, jamais sur l'anneau (relevés d'étalonnage intacts),
// et se suspend pendant que l'IQ du canal part vers l'analyse du signal (mesures non faussées).
static const float NB_K[4] = { 0.0f, 30.0f, 20.0f, 12.0f };   // seuil en puissance : 14,8 / 13 / 10,8 dB
#define NB_ADV_S 3e-6
#define NB_HANG_S 15e-6
#define NB_RUN_MAX_S 500e-6
#define NB_TAU_S 0.02
static struct { float avg; long hold, run; uint64_t blanked, seen; } NB;

// masque du bloc [g_tail, g_tail + n) : 1 = échantillon effacé ; rend le nombre d'échantillons effacés
static int nb_block(uint8_t *mask, int n, int level) {
    const float k = NB_K[level], a = (float)(1.0 / (g_fs * NB_TAU_S));
    const long adv = lround(g_fs * NB_ADV_S), hang = lround(g_fs * NB_HANG_S), run_max = lround(g_fs * NB_RUN_MAX_S);
    int count = 0;
    memset(mask, 0, (size_t)n);
    for (int i = 0; i < n; i++) {
        uint64_t j = (g_tail + i) & (RING_SIZE - 1);
        float x = g_ring[2 * j], y = g_ring[2 * j + 1], pw = x * x + y * y;
        if (NB.avg <= 0) { NB.avg = pw > 0 ? pw : 1.0f; continue; }
        float thr = k * NB.avg;
        int trig = pw > thr;
        if (trig) NB.hold = hang;
        if (NB.hold > 0) {
            NB.hold--;
            if (++NB.run > run_max) {                  // trop long pour une impulsion : on lâche, la moyenne se recale
                NB.hold = 0; NB.run = 0; NB.avg = pw;
                continue;
            }
            mask[i] = 1;
            if (trig) for (long b = i - 1; b >= 0 && b >= i - adv; b--) mask[b] = 1;
        } else {
            NB.run = 0;
        }
        NB.avg += a * ((trig ? thr : pw) - NB.avg);
    }
    for (int i = 0; i < n; i++) count += mask[i];
    NB.blanked += (uint64_t)count; NB.seen += (uint64_t)n;
    return count;
}

// ---------------------------------------------------------------- commandes (entrée standard)
static void *command_thread(void *arg) {
    (void)arg;
    char line[256];
    while (!g_stop && fgets(line, sizeof line, stdin)) {
        double hz; int lna, gr; double rate;
        char mode[8], ant; int bw, on, ms; double sql;
        if (sscanf(line, "freq %lf", &hz) == 1 && hz >= 1e3 && hz <= 2e9) {
            pthread_mutex_lock(&g_dlock);
            g_freq = hz; g_dirty = 1;                 // le canal écouté est repéré par rapport au centre
            chans_retune();                           // canaux de fond aussi (1.7)
            pthread_mutex_unlock(&g_dlock);
            drv_set_freq(hz);
        } else if (sscanf(line, "demod %lf %7s %d", &hz, mode, &bw) == 3 && mode_of(mode) >= 0 && bw >= 100
                   && bw <= 15000 && fabs(hz - g_freq) <= g_fs / 2) {
            pthread_mutex_lock(&g_dlock);
            g_dfreq = hz; g_mode = mode_of(mode); g_dbw = bw; g_dirty = 1;
            pthread_mutex_unlock(&g_dlock);
        } else if (sscanf(line, "sql %lf", &sql) == 1 && sql >= 0 && sql <= 40) {
            g_sql = sql;
        } else if (sscanf(line, "audio %d", &on) == 1 && (on == 0 || on == 1)) {
            g_audio = on;
        } else if (sscanf(line, "iq %d", &on) == 1 && (on == 0 || on == 1)) {
            g_iq = on;
        } else if (sscanf(line, "gain %d %d", &lna, &gr) == 2 && lna >= 0 && lna <= 9 && gr >= 20 && gr <= 59) {
            g_lna = lna; g_gr = gr;
            mark("gain");
            drv_set_gain(lna, gr);
        } else if (sscanf(line, "ant %c", &ant) == 1 && (ant == 'A' || ant == 'B')) {
            mark("ant");
            if (drv_set_ant(ant)) {
                g_ant = ant;
                json_frame("{\"t\":\"event\",\"name\":\"ant\",\"ant\":\"%c\"}", ant);
            } else {
                json_frame("{\"t\":\"event\",\"name\":\"refused\",\"detail\":\"entrée d'antenne non réglable sur ce SDR\"}");
            }
        } else if (sscanf(line, "meas %d", &ms) == 1 && ms >= 10 && ms <= 10000) {
            g_meas_req_ms = ms;
        } else if (sscanf(line, "agc %d", &lna) == 1 && (lna == 0 || lna == 1)) {
            g_agc = lna;
            drv_set_agc(lna);
        } else if (sscanf(line, "zoom %d %lf", &on, &hz) == 2 && zoom_ok(on) && fabs(hz) <= g_fs / 2) {
            g_zoom = on; g_zoom_off = hz;
        } else if (sscanf(line, "nb %d", &on) == 1 && on >= 0 && on <= 3) {
            g_nb = on;
        } else if (sscanf(line, "rate %lf", &rate) == 1 && rate >= 1 && rate <= 25) {
            g_rate = rate;
        } else if (!strncmp(line, "chan ", 5)) {
            chan_command(line);
        } else if (!strncmp(line, "quit", 4)) {
            break;
        } else {
            json_frame("{\"t\":\"event\",\"name\":\"refused\",\"detail\":\"commande inconnue ou hors limites\"}");
        }
    }
    g_stop = 1;                                  // entrée fermée (module parti) ou « quit » : arrêt propre
    pthread_cond_broadcast(&g_cond);
    return NULL;
}

// ---------------------------------------------------------------- relevés de l'étalonnage (fil principal)
static void meas_flush(int n_block) {
    if (M.n == 0) return;
    char buf[1000];
    int k = snprintf(buf, sizeof buf, "{\"t\":\"meas\",\"at\":%llu,\"blk\":%d,\"fs\":%.0f,\"db\":[",
                     (unsigned long long)M.at, n_block, g_fs);
    for (int i = 0; i < M.n && k < 900; i++) k += snprintf(buf + k, sizeof buf - k, "%s%.1f", i ? "," : "", M.db[i]);
    k += snprintf(buf + k, sizeof buf - k, "],\"ndb\":[");
    for (int i = 0; i < M.n && k < 940; i++) k += snprintf(buf + k, sizeof buf - k, "%s%.1f", i ? "," : "", M.ndb[i]);
    k += snprintf(buf + k, sizeof buf - k, "],\"pk\":[");
    for (int i = 0; i < M.n && k < 980; i++) k += snprintf(buf + k, sizeof buf - k, "%s%.1f", i ? "," : "", M.pk[i]);
    if (k < (int)sizeof buf - 3) { buf[k++] = ']'; buf[k++] = '}'; write_frame(FRAME_JSON, buf, (uint32_t)k, NULL, 0); }
    M.n = 0;
}

static void meas_begin(int n_block) {
    int ms = g_meas_req_ms;
    g_meas_req_ms = 0;
    memset(&M, 0, sizeof M);
    M.left = (int)ceil(ms / 1000.0 * g_fs / n_block);
    M.at = g_tail;
}

static void meas_block(int n_block) {
    /* Un bloc de n_block échantillons (ceux que la FFT vient de prendre, à partir de g_tail) : DFT d'UNE case sur la
       fréquence écoutée (porteuse) et 5 kHz au-dessus (bruit), par rotation d'un oscillateur (pas de sin / cos par
       échantillon), crête des voies I et Q. Niveaux en dBFS (porteuse pleine échelle = 0). */
    double off = (g_dfreq >= 0 ? g_dfreq : g_freq) - g_freq;
    double w = -2.0 * M_PI * off / g_fs, wn = -2.0 * M_PI * (off + MEAS_NOISE_OFF) / g_fs;
    double cr = cos(M.ph), ci = sin(M.ph), sr = cos(w), si = sin(w);
    double nr_ = cos(M.phn), ni_ = sin(M.phn), tr = cos(wn), ti = sin(wn);
    double zr = 0, zi = 0, yr = 0, yi = 0; int pk = 0;
    if (M.n == 0) M.at = g_tail;
    for (int i = 0; i < n_block; i++) {
        uint64_t k = (g_tail + i) & (RING_SIZE - 1);
        double a = g_ring[2 * k], b = g_ring[2 * k + 1];
        zr += a * cr - b * ci; zi += a * ci + b * cr;
        yr += a * nr_ - b * ni_; yi += a * ni_ + b * nr_;
        double t1 = cr * sr - ci * si; ci = cr * si + ci * sr; cr = t1;
        double t2 = nr_ * tr - ni_ * ti; ni_ = nr_ * ti + ni_ * tr; nr_ = t2;
        int m = abs((int)a) > abs((int)b) ? abs((int)a) : abs((int)b);
        if (m > pk) pk = m;
    }
    M.ph = fmod(M.ph + w * n_block, 2.0 * M_PI);
    M.phn = fmod(M.phn + wn * n_block, 2.0 * M_PI);
    double scale = 1.0 / ((double)n_block * 32768.0);
    double amp = sqrt(zr * zr + zi * zi) * scale, namp = sqrt(yr * yr + yi * yi) * scale;
    if (M.pr != 0 || M.pi_ != 0) {                       // phase entre deux blocs : écart de fréquence de la porteuse
        double dr = zr * M.pr + zi * M.pi_, di = zi * M.pr - zr * M.pi_;
        M.dphi += atan2(di, dr); M.ndphi++;
    }
    M.pr = zr; M.pi_ = zi;
    M.db[M.n] = (float)(20.0 * log10(amp + 1e-12));
    M.ndb[M.n] = (float)(20.0 * log10(namp + 1e-12));
    M.pk[M.n] = (float)(20.0 * log10(pk / 32768.0 + 1e-9));
    M.n++;
    if (M.n == MEAS_BATCH) meas_flush(n_block);
    if (--M.left == 0) {
        meas_flush(n_block);
        double foff = M.ndphi ? M.dphi / M.ndphi / (2.0 * M_PI * n_block / g_fs) : 0.0;
        json_frame("{\"t\":\"meas_end\",\"foff_hz\":%.2f,\"blocks\":%ld,\"overload\":%d,\"gain_db\":%.2f,\"gr_now\":%d}",
                   foff, M.ndphi + 1, g_overload, g_gain_db, g_gr_now);
    }
}

// ---------------------------------------------------------------- arguments
static int is_pow2(int v) { return v > 0 && (v & (v - 1)) == 0; }

static int parse_args(int argc, char **argv, int *list) {
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--list")) { *list = 1; continue; }
        if (!strcmp(a, "--version")) { printf("sdr-core %s\n", CORE_VERSION); exit(0); }
        if (!v) { fprintf(stderr, "argument sans valeur : %s\n", a); return 0; }
        i++;
        if (!strcmp(a, "--serial")) g_serial = v;
        else if (!strcmp(a, "--iq-file")) g_iq_file = v;
        else if (!strcmp(a, "--fs")) g_fs = atof(v);
        else if (!strcmp(a, "--freq")) g_freq = atof(v);
        else if (!strcmp(a, "--bw")) g_bw = atoi(v);
        else if (!strcmp(a, "--decim")) g_decim = atoi(v);
        else if (!strcmp(a, "--chan-threads")) g_chan_threads = atoi(v);
        else if (!strcmp(a, "--lna")) g_lna = atoi(v);
        else if (!strcmp(a, "--gr")) g_gr = atoi(v);
        else if (!strcmp(a, "--ant")) g_ant = v[0];
        else if (!strcmp(a, "--fft")) g_fft = atoi(v);
        else if (!strcmp(a, "--bins")) g_bins = atoi(v);
        else if (!strcmp(a, "--rate")) g_rate = atof(v);
        else if (!strcmp(a, "--zoom")) g_zoom = atoi(v);
        else if (!strcmp(a, "--nb")) g_nb = atoi(v);
        else if (!strcmp(a, "--zoom-off")) g_zoom_off = atof(v);
        else if (!strcmp(a, "--agc")) g_agc = atoi(v);
        else if (!strcmp(a, "--dfreq")) g_dfreq = atof(v);
        else if (!strcmp(a, "--mode")) g_mode = mode_of(v);
        else if (!strcmp(a, "--dbw")) g_dbw = atoi(v);
        else if (!strcmp(a, "--sql")) g_sql = atof(v);
        else if (!strcmp(a, "--driver")) {
            if (!strcmp(v, "sdrplay")) g_driver = 0;
            else if (!strcmp(v, "rtlsdr")) g_driver = 1;
            else { fprintf(stderr, "pilote inconnu : %s\n", v); return 0; }
        }
        else { fprintf(stderr, "argument inconnu : %s\n", a); return 0; }
    }
    if (*list) return 1;
    if (g_dfreq < 0) g_dfreq = g_freq;
    if (!g_serial && !g_iq_file) { fprintf(stderr, "--serial (ou --iq-file) obligatoire\n"); return 0; }
    if (g_fs < 2e5 || g_fs > 10e6 || g_freq < 1e3 || g_freq > 2e9 || g_lna < 0 || g_lna > 9 || g_gr < 20 || g_gr > 59
        || !is_pow2(g_fft) || g_fft < 512 || g_fft > 16384 || !is_pow2(g_bins) || g_bins < 128 || g_bins > g_fft
        || g_rate < 1 || g_rate > 25 || (g_ant != 'A' && g_ant != 'B') || (g_agc != 0 && g_agc != 1)
        || g_mode < 0 || g_dbw < 100 || g_dbw > 15000 || g_sql < 0 || g_sql > 40 || fabs(g_dfreq - g_freq) > g_fs / 2
        || g_chan_threads < 0 || g_chan_threads > CHAN_THREADS_MAX + 1 || !zoom_ok(g_zoom) || fabs(g_zoom_off) > g_fs / 2 || g_nb < 0 || g_nb > 3
        || (g_decim != 1 && g_decim != 2 && g_decim != 4 && g_decim != 8 && g_decim != 16 && g_decim != 32)
        || (g_decim > 1 && (g_driver != 0 || g_fs * g_decim < 2e6 || g_fs * g_decim > 10e6))) {
        fprintf(stderr, "réglage hors limites\n");
        return 0;
    }
    return 1;
}

// ---------------------------------------------------------------- programme
int main(int argc, char **argv) {
    int list = 0;
    if (!parse_args(argc, argv, &list)) return 2;
    if (list) {
        int first = 1, service = 0;
        float ver = 0;
        (void)first;
        printf("{\"devices\":[");
#ifndef SDR_NO_SDRPLAY
        service = api_list(&first, &ver);
#endif
#ifdef SDR_RTLSDR
        rtl_list(&first);
#endif
        if (service) printf("],\"api\":%.2f}\n", ver);
#ifndef SDR_NO_SDRPLAY
        else printf("],\"api\":null,\"error\":\"service\"}\n");
#else
        else printf("],\"api\":null}\n");
#endif
        return 0;
    }
    signal(SIGINT, on_signal); signal(SIGTERM, on_signal); signal(SIGPIPE, SIG_IGN);
    g_ring = malloc(sizeof(int16_t) * 2 * RING_SIZE);
    if (!g_ring) fatal(6, "memory", "anneau");

    pthread_t src = 0, cmd;
    if (g_iq_file) {
        json_frame("{\"t\":\"started\",\"serial\":\"fichier\",\"hw\":0,\"api\":null,\"core\":\"%s\"}", CORE_VERSION);
        pthread_create(&src, NULL, file_thread, NULL);
    } else if (g_driver == 1) {
#ifdef SDR_RTLSDR
        rtl_start();
#else
        fatal(4, "service", "sdr-core compilé sans librtlsdr (clés RTL-SDR)");
#endif
    } else {
#ifndef SDR_NO_SDRPLAY
        api_start();
#else
        fatal(4, "service", "sdr-core compilé sans l'API SDRplay");
#endif
    }
    pthread_create(&cmd, NULL, command_thread, NULL);

    const int N = g_fft, B = g_bins, group = N / B;
    float complex *in = malloc(sizeof(float complex) * N), *out = malloc(sizeof(float complex) * N);
    float *win = malloc(sizeof(float) * N), *acc = calloc(N, sizeof(float));
    uint8_t *line = malloc(B);
    float complex *raw = malloc(sizeof(float complex) * N);
    uint8_t *nbmask = calloc((size_t)N, 1);
    fftplan plan = fft_create_plan(N, in, out, LIQUID_FFT_FORWARD, 0);
    double wsum = 0;
    for (int i = 0; i < N; i++) { win[i] = 0.5f - 0.5f * cosf(2.0f * (float)M_PI * i / (N - 1)); wsum += win[i]; }
    const float norm = (float)(1.0 / (wsum * wsum * 32768.0 * 32768.0));
    int nacc = 0;
    uint64_t consumed = 0, next_line_at = 0;
    double last_status = now_s();

    while (!g_stop) {
        pthread_mutex_lock(&g_lock);
        while (!g_stop && g_head - g_tail < (uint64_t)N) {      // attente bornée : un signal n'a pas à réveiller
            struct timespec until;
            clock_gettime(CLOCK_REALTIME, &until);
            until.tv_nsec += 200000000L;
            if (until.tv_nsec >= 1000000000L) { until.tv_sec++; until.tv_nsec -= 1000000000L; }
            pthread_cond_timedwait(&g_cond, &g_lock, &until);
        }
        uint64_t avail = g_head - g_tail;
        pthread_mutex_unlock(&g_lock);
        if (g_stop) break;
        uint64_t per_line = (uint64_t)(g_fs / g_rate);
        uint64_t ffts_line = per_line / (uint64_t)N, skip = ffts_line > MAX_FFT_PER_LINE ? ffts_line / MAX_FFT_PER_LINE : 1;
        const int zoom_now = g_zoom; const double off_now = g_zoom_off, rate_now = g_rate;   // lus une fois par tour
        if (zoom_now >= 2 && (Z.zoom != zoom_now || Z.off != off_now || Z.rate != rate_now)) {
            zoom_build(zoom_now, off_now, rate_now, N);
            memset(acc, 0, sizeof(float) * N); nacc = 0;
        } else if (zoom_now < 2 && Z.zoom) {
            zoom_free();
        }
        const int zoomed = zoom_now >= 2;
        while (avail >= (uint64_t)N && !g_stop) {
            const int nb_level = g_iq ? 0 : g_nb;            // suspendu pendant l'analyse du signal (IQ du canal)
            const int blanked = nb_level ? nb_block(nbmask, N, nb_level) : 0;
            if (!nb_level) { NB.avg = 0; NB.hold = NB.run = 0; }
            if (!zoomed && ((consumed / N) % skip) == 0) {
                for (int i = 0; i < N; i++) {
                    uint64_t k = (g_tail + i) & (RING_SIZE - 1);
                    in[i] = (blanked && nbmask[i]) ? 0 : (g_ring[2 * k] + I * g_ring[2 * k + 1]) * win[i];
                }
                fft_execute(plan);
                for (int i = 0; i < N; i++) acc[i] += crealf(out[i]) * crealf(out[i]) + cimagf(out[i]) * cimagf(out[i]);
                nacc++;
            }
            if (g_meas_req_ms > 0) meas_begin(N);
            if (M.left > 0) meas_block(N);
            const int chans = g_chan_count > 0;
            if (g_audio || g_iq || zoomed || chans) {         // son démodulé / IQ du canal / vrai zoom / canaux : TOUS
                for (int i = 0; i < N; i++) {
                    uint64_t k = (g_tail + i) & (RING_SIZE - 1);
                    raw[i] = (blanked && nbmask[i]) ? 0 : (g_ring[2 * k] + I * g_ring[2 * k + 1]) * (1.0f / 32768.0f);
                }
                if (g_audio || g_iq) demod_feed(raw, (unsigned int)N);
                if (zoomed) zoom_feed(raw, (unsigned int)N);
                if (chans) chans_step(raw, (unsigned int)N, g_tail);
            }
            if (!chans && (FZ.ready || g_chan_slots())) chans_idle();   // aucun canal : fermetures faites, canaliseur libéré
            pthread_mutex_lock(&g_lock);
            g_tail += N;
            pthread_mutex_unlock(&g_lock);
            avail -= N; consumed += N;
            if (consumed >= next_line_at && zoomed && (Z.nacc > 0 || Z.filled >= (unsigned int)Z.n)) {
                zoom_line(line, B);                            // vrai zoom (1.5) : fenêtre centrée sur centre + décalage
                double cdb = g_chan_db;
                uint16_t clevel = (g_audio && cdb > -190.0) ? (uint16_t)fmin(65535.0, fmax(1.0, (cdb + 200.0) * 10.0 + 0.5)) : 0;
                struct { double center, span; uint16_t bins, level; } __attribute__((packed)) h = { g_freq + Z.off, g_fs / Z.zoom, (uint16_t)B, clevel };
                write_frame(FRAME_LINE, &h, sizeof h, line, (uint32_t)B);
                next_line_at = consumed + per_line;
            } else if (consumed >= next_line_at && !zoomed && nacc > 0) {
                // ligne : case 0 = fréquence la plus basse (FFT recentrée), max sur chaque groupe de cases
                int zoom = 1, shown = N / zoom;
                long start = N / 2 + lround(g_zoom_off * N / g_fs) - shown / 2;      // en cases recentrées (0 = bas)
                if (start < 0) start = 0;
                if (start > N - shown) start = N - shown;
                for (int b = 0; b < B; b++) {
                    long c0 = start + (long)b * shown / B, c1 = start + (long)(b + 1) * shown / B;
                    if (c1 <= c0) c1 = c0 + 1;
                    float best = 0;
                    for (long c = c0; c < c1; c++) {
                        int k = (int)((c + N / 2) % N);
                        if (acc[k] > best) best = acc[k];
                    }
                    float db = 10.0f * log10f(best / nacc * norm + 1e-30f);
                    float q = (db - DB_MIN) / DB_STEP;
                    line[b] = q <= 0 ? 0 : q >= 255 ? 255 : (uint8_t)(q + 0.5f);
                }
                (void)group;
                double lcenter = g_freq + (start + shown / 2.0 - N / 2.0) * g_fs / N, lspan = g_fs / zoom;
                // niveau du canal écouté (S-SDR de la page) : (dBFS + 200) x 10, 0 = pas d'écoute (station 0.250.0)
                double cdb = g_chan_db;
                uint16_t clevel = (g_audio && cdb > -190.0) ? (uint16_t)fmin(65535.0, fmax(1.0, (cdb + 200.0) * 10.0 + 0.5)) : 0;
                struct { double center, span; uint16_t bins, level; } __attribute__((packed)) h = { lcenter, lspan, (uint16_t)B, clevel };
                write_frame(FRAME_LINE, &h, sizeof h, line, (uint32_t)B);
                memset(acc, 0, sizeof(float) * N); nacc = 0;
                next_line_at = consumed + per_line;
            }
        }
        double t = now_s();
        if (t - last_status >= 1.0) {
            spread_update(t - last_status);
            last_status = t;
            json_frame("{\"t\":\"status\",\"fs\":%.0f,\"freq\":%.0f,\"lna\":%d,\"gr\":%d,\"ant\":\"%c\",\"rate\":%.1f,"
                       "\"bins\":%d,\"agc\":%d,\"gr_now\":%d,\"gain_db\":%.1f,\"overload\":%d,\"samples\":%llu,"
                       "\"drops\":%llu,\"gaps\":%llu,\"audio\":%d,\"dfreq\":%.0f,\"mode\":\"%s\",\"dbw\":%d,"
                       "\"sql\":%.1f,\"sql_open\":%d,\"chan_db\":%.1f,\"noise_db\":%.1f,\"zoom\":%d,\"iq\":%d,"
                       "\"res_hz\":%.1f,\"zfft\":%d,\"nb\":%d,\"nb_pct\":%.3f,\"chans\":%d,\"chan_threads\":%d}",
                       g_fs, g_freq, g_lna, g_gr, g_ant, g_rate, B, g_agc, g_gr_now, g_gain_db, g_overload,
                       (unsigned long long)g_samples, (unsigned long long)g_drops, (unsigned long long)g_gaps,
                       g_audio, g_dfreq, MODE_NAMES[g_mode], g_dbw, g_sql, g_sql_open,
                       (g_audio || g_iq) ? g_chan_db : -200.0, (g_audio || g_iq) ? g_noise_db : -200.0, g_zoom, g_iq,
                       Z.zoom ? g_fs / Z.dec / Z.n : g_fs / N, Z.zoom ? Z.n : N,    // finesse d'une case (Hz), taille de la FFT
                       g_iq ? 0 : g_nb, NB.seen ? 100.0 * (double)NB.blanked / (double)NB.seen : 0.0,   // NB : part effacée
                       (int)g_chan_count, chans_batch_want() > 1 ? CP.n + 1 : 1);
            NB.blanked = NB.seen = 0;
        }
    }
#ifndef SDR_NO_SDRPLAY
    api_stop();
#endif
#ifdef SDR_RTLSDR
    rtl_stop();
#endif
    if (src) pthread_join(src, NULL);
    json_frame("{\"t\":\"stopped\"}");
    fflush(stdout);
    _exit(0);       // pas exit() : il verrouille stdin, que le fil des commandes tient dans fgets (interblocage)
}
