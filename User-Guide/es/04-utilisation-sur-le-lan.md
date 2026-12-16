# 4. Usar la estación en la red local

La red local es el Wi-Fi o el cable de casa: el teléfono y la estación están detrás del mismo router.

Tres páginas de la estación se abren en el navegador, cada una por separado, en su propio puerto de la misma dirección:

![Tres páginas de la estación en el navegador](images/applis.svg)

## 4.1 Una dirección fija para la estación

En tu router, **reserva una dirección IP** para el PC de la estación (reserva DHCP). El certificado creado por el asistente
lleva la dirección del PC: si cambia, el navegador y la aplicación dejarán de reconocerlo. Tras un
cambio de dirección, vuelve a lanzar el asistente (menú 2.1) para rehacer el certificado.

La dirección que usar se muestra en la cabecera de openRemoteTRX Console y en el diagnóstico.

## 4.2 La página web

1. En el teléfono o en un PC: `https://<direccion-de-la-estacion>:8443`
2. El navegador indica un **certificado no reconocido**: es lo esperado (certificado creado por tu estación, no por una
   autoridad). «Avanzado» y luego «Continuar». Solo se hace una vez por dispositivo.
3. Conéctate con la cuenta creada por el asistente (Intro en la contraseña basta).

> **Contraseña recordada por el navegador.** Chrome **nunca** guarda una contraseña en una página cuyo
> certificado no está reconocido, ni siquiera después de «Continuar». La solución: instalar una vez, en cada dispositivo,
> la **autoridad de tu estación** (abajo). Después, ningún aviso más y la contraseña se recuerda.

### Instalar la autoridad de la estación (una vez por dispositivo)

1. En la estación, openRemoteTRX Console, menú **4.4** «Certificado HTTPS de la estación»: opción **1** (rehacer el certificado, firmado
   por la autoridad de la estación), luego reiniciar la estación cuando la consola lo proponga. La huella del certificado
   cambia: **vuelve a emparejar la aplicación Android** (menú 4.1).
2. En el dispositivo, abre la página de la estación: debajo de la contraseña, toca **«Instalar el certificado de la
   estación»** (o abre `https://<direccion-de-la-estacion>:8443/station-ca.crt`).
3. **Windows**: abre el archivo descargado, «Instalar certificado», «Usuario actual», «Colocar todos los
   certificados en el siguiente almacén», **«Entidades de certificación raíz de confianza»**, Finalizar, luego
   acepta el aviso de Windows. Cierra **todas** las ventanas de Chrome y vuelve a abrirlo.
   Atención: con «Seleccionar automáticamente el almacén», Windows lo guarda en «Personal», donde Chrome
   lo ignora (dirección siempre tachada en rojo): repite la instalación eligiendo bien el almacén.
4. **Android**: Ajustes, Seguridad (o «Seguridad y privacidad»), Más ajustes de seguridad,
   Instalar desde el almacenamiento (o «Cifrado y credenciales»), **«Certificado de CA»**, elige el archivo
   descargado y confirma. Vuelve a abrir Chrome.
5. Abre la página: ningún aviso más; conéctate, Chrome propone guardar la contraseña.

> Esta autoridad **solo** puede garantizar direcciones privadas (red local, VPN) y los nombres de tu estación: aunque
> su clave fuera robada, no permitiría imitar otro sitio (banco…) en tus dispositivos.

Lo que debes ver: frecuencia y modo que siguen al transceptor, S-metro, audio recibido (toca el botón del sonido si el
navegador lo ha bloqueado).

Para **transmitir**, la página necesita el **micrófono**: el navegador lo pide en la primera transmisión. Solo lo
propone en HTTPS, de ahí el certificado.

> **Seguridad.** El PTT es un **conmutador**: una pulsación para transmitir, una pulsación para volver a recepción. El estado
> mostrado es el que confirma la estación, nunca una suposición. **STOP** corta en cualquier momento. **STOP mantenido
> 3 segundos** (gran cuenta atrás en el centro de la pantalla, soltar cancela) abre una ventana: «Desconectarse», o «Apagar el TRX a
> distancia» (con una confirmación; solo si el encendido a distancia está en servicio, menú 2.8). Una página oculta
> (otra pestaña, pantalla bloqueada) detiene la transmisión.
>
> **Transceptor apagado.** Una banda roja «EQUIPO APAGADO» lo indica. Si el encendido a distancia está en servicio, tu conexión
> vuelve a encender el transceptor por sí sola: una ventana muestra las etapas (puertos serie comprobados, orden, arranque, relectura) y,
> en caso de fallo, un mensaje claro con «Reintentar» y «Continuar sin el equipo»; el botón «Encender el equipo»
> de la banda hace lo mismo. Una reconexión automática nunca vuelve a encender el transceptor. La aplicación hace lo mismo
> (su STOP corta desde la pulsación); en el coche, Android Auto muestra «EQUIPO APAGADO» o «ENCENDIENDO EL EQUIPO…» como título.

### La pantalla de conexión

Tras la imagen de bienvenida, la página muestra la pantalla **«Conexión a la estación»**: usuario, contraseña,
**Modelo de página** e idioma. Antes incluso de la contraseña, tres indicadores dicen si la **estación** es
accesible, su **versión** y si el **equipo** está encendido, apagado o desconocido (la estación puede no decirlo:
ajuste `[network] public_status` de `station.toml`, activo por defecto; no revela nada más). **«Micrófono y
sonido…»** abre los ajustes de micrófono, sonido y enlace; **«Volver a la conexión»** vuelve a la pantalla.

### Dos presentaciones: modelo A y modelo B

- **Modelo A**: la página clásica, para teléfono, tableta y ventanas pequeñas.
- **Modelo B**: la presentación **pantalla grande en horizontal** de un ordenador (al menos 1400 × 860 puntos). A la
  izquierda, la columna habitual, ordenada en dos grupos con título, **Recepción** y **Transmisión** (PTT, STOP, el
  **candado** «Transmisión permitida», EQ y **Pitido roger** en el grupo Transmisión); en el centro, el **espectro
  del equipo** arriba y una **pantalla con pestañas** debajo (SDR, ROE, Libro, Cluster, Audio TX, Grabaciones,
  Difusión, FreeDV, SELCALL: solo las funciones que ofrece tu estación); a la derecha, las pestañas **Memorias**,
  **Amigos**, **Monitoring** y **SDR** (ajustes del SDR, presente cuando la pestaña SDR se muestra en el centro);
  arriba, **Abrir la consola**, **Ajustes** y **Zoom**; abajo, una barra de estado (enlace, red, máquina, versión,
  hora UTC). Un punto rojo en una pestaña señala una herramienta que puede transmitir. A partir de 2200 puntos de
  ancho, se muestran dos pestañas lado a lado.

En el modelo B:

- la **barra entre el espectro y las pestañas** se arrastra con el ratón (o las flechas arriba / abajo) para
  repartir la altura; un doble clic devuelve el reparto original; el dispositivo lo recuerda;
- **Zoom** amplía o reduce toda la página (de 50 a 200 %), como el zoom del navegador;
- el icono **⛶** a la derecha del zoom pone el navegador en **pantalla completa** (pulsar de nuevo o Esc para salir); para tener una ventana sin barra de direcciones, pestañas ni favoritos sin pantalla completa, abre la página como aplicación: Chrome, menú ⋮ → «Enviar, guardar y compartir» → «Crear acceso directo…» marcando «Abrir como ventana» (o «Instalar página como aplicación»); Edge, menú … → «Aplicaciones» → «Instalar este sitio como una aplicación»;
- el **candado** sustituye a la casilla «Transmisión permitida»: cerrado y rojo, la página no transmite; abierto y
  verde, la transmisión está permitida (la misma regla que antes);
- **Pitido roger** activa o desactiva el pitido roger de la estación (el mismo ajuste que en la sección de pitidos);
- **⧉** junto a las pestañas **SDR**, **Cluster** y **Libro**: el SDR (waterfall y ajustes), el Cluster o el Libro pasan a una **ventana aparte** del navegador
  (pantalla grande, segunda pantalla); en la página, la pestaña pasa a «SDR ⧉» o «Cluster ⧉» (tocarla muestra la ventana) y **↩** la
  devuelve; cerrar esa ventana, o la página, también la devuelve. El dispositivo recuerda tamaño y posición. Si no se
  abre nada, permita las ventanas emergentes para la página de la estación. Nada de lo que transmite se separa nunca;
- controles **Volumen** y **SQL** uno al lado del otro (grupo Recepción): Volumen = volumen general de la página, audio del TRX y del SDR juntos, recordado por el dispositivo; en la sección **SDR**, **NB** sigue a **FIL** y **Escuchar el SDR** lleva un contorno amarillo durante la escucha; el teclado de frecuencias se abre en el centro de la ventana;
- **Ajustes**: las secciones son pestañas, ordenadas por grupo (Audio, Funciones, Pantalla, Estación, Diagnóstico);
  solo se muestra una sección. **Calidad de la red** y **Trazador CAT** tienen un **⧉** que las abre en una ventana
  grande aparte (funciona como arriba);
- en los ajustes del **SDR**, la frecuencia escuchada y el centro del waterfall se muestran como la del equipo:
  un **toque** (o un clic) abre el teclado; los modos son botones, **FIL** pasa al filtro siguiente, y **Vista** (anchura
  mostrada: 2 MHz, 1 MHz, 500, 250, 125, 62,5, 31 kHz, para ver una estación en detalle; cuanto más estrecha la vista, más fino el detalle: hasta 8 Hz por punto a 31 kHz, indicado tras la anchura), **Anchura**, **Antena** y **líneas/s**
  pasan al valor siguiente con cada pulsación;
- la **señal de prueba** (dos tonos, portadora) está en la pestaña **Difusión**;
- para desconectar: **pulsación larga en STOP** (el botón Desconectar sigue en Ajustes, sección Audio).

Se elige en **Modelo de página** (pantalla de conexión, o Ajustes, sección Pantalla): **Automático** (B en una
pantalla grande de ordenador, A en otro caso), **Modelo A** o **Modelo B**. El aparato lo recuerda. El cambio nunca
ocurre durante una transmisión: espera la vuelta a recepción. Si creaste tu propia disposición con el diseñador,
esta tiene prioridad y la página se queda en modelo A.

**Funciones mostradas en este aparato** (Ajustes, sección Pantalla): desmarca una función opcional para ocultarla
(su pestaña desaparece); **«Mostrar todo»** las vuelve a mostrar. Ocultar no detiene nada ni cambia nada en la
estación: una función en marcha sigue señalada por su indicador. PTT, STOP y las alertas nunca se ocultan.

## 4.3 Varios dispositivos, varios usuarios

Regla sencilla: **una cuenta por dispositivo**, con el nombre del dispositivo (`PC`, `S25`, `tableta`…), aunque sean
tuyos. Una misma cuenta abierta en un segundo dispositivo **cierra la conexión del primero** (y corta su transmisión si
estaba transmitiendo). Con una cuenta por dispositivo, la estación sabe cuál transmite, y puedes retirar un solo dispositivo (teléfono
perdido) sin tocar los demás.

Todo se hace en el menú **4.3 «Cuentas de operador»** de openRemoteTRX Console:

- **añadir** una cuenta: usuario, contraseña (Intro = se genera una contraseña robusta, anótala), luego el
  **código QR de emparejamiento** de esta cuenta para la aplicación;
- **cambiar una contraseña** (una contraseña olvidada se sustituye: la estación no la conoce en claro);
- **desactivar** una cuenta (teléfono perdido o prestado), y luego reactivarla;
- **eliminar** una cuenta.

La estación aplica los cambios en unos segundos, sin reiniciar; la conexión de una cuenta desactivada,
eliminada o cuya contraseña ha cambiado se cierra de inmediato. La última cuenta de operador activa no se puede
desactivar ni eliminar. Solo una persona puede transmitir a la vez. Para oyentes sin ninguna orden, prefiere
los **visitantes** (menú 4.2, parte 9).

## 4.4 La aplicación Android

La aplicación («openRemoteTRX», Android 10 o más reciente) aporta lo que la página no puede hacer: transmisión
que continúa con la pantalla apagada, botón de unos auriculares, Android Auto, modo conducción.

1. Instala la aplicación (prueba por invitación, parte 0).
2. En la estación, menú **4.1**: openRemoteTRX Console muestra la dirección, las cuentas, la huella del certificado y un
   **código QR** (sin contraseña).
3. En la aplicación: «**Escanear el código QR de la estación**». La dirección, el usuario y la huella se
   rellenan; introduce la contraseña.
4. Conéctate: misma comprobación que para la página (frecuencia, audio recibido), luego una prueba de transmisión con carga
   ficticia y STOP.

La huella del certificado protege el enlace: la aplicación rechaza una estación cuyo certificado ha cambiado.
Tras un nuevo certificado (cambio de dirección), repite el emparejamiento.

> **Seguridad.** En el coche, el PTT táctil del teléfono está oculto (modo conducción): usa Android Auto, el
> mando por voz o los botones del volante, y respeta el código de circulación.
