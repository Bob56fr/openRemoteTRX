# 5. Usar la estación a distancia (fuera de la red local)

La estación no gestiona la red: escucha en una dirección y un puerto, y protege el acceso con usuario y
contraseña. Eres tú quien elige cómo tu teléfono la alcanza desde el exterior. La guía técnica completa:
https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant.md

## 5.1 Elegir: VPN o puerto abierto

| | A. VPN (recomendado) | B. Puerto abierto en el router |
|---|---|---|
| Principio | una VPN une el teléfono a la red de la estación | el router redirige un puerto de Internet hacia la estación |
| Ejemplos | WireGuard (a menudo integrado en el router), Tailscale, OpenVPN | router + nombre de dominio + certificado reconocido |
| Visible desde Internet | nada | la página de conexión |
| Audio (WebRTC, UDP) | pasa sin más | pasa a menudo, **no siempre** (router estricto, dirección compartida por el operador) |

Elige la VPN si dudas: no se expone nada, y el audio pasa.

Más sencillo aún, sin configurar nada: el **acceso por Internet de rf-diy.com** (5.5).

## 5.2 Opción A: VPN

1. Instala la VPN que prefieras: servidor en el router o en el PC de la estación, cliente en el teléfono.
   Para Tailscale, una guía dedicada: https://github.com/Bob56fr/openRemoteTRX/blob/main/docs/acces-distant-tailscale.md
2. **Un perfil VPN por dispositivo**, nunca compartido. Dos dispositivos con el mismo perfil se roban el enlace: cortes
   cada 15 a 30 segundos.
3. Si la VPN llega **a tu red local** (VPN del router): nada que cambiar en la estación, usa la misma dirección
   que en casa. Si la VPN da al PC de la estación **una dirección aparte** (Tailscale, WireGuard en el PC):
   vuelve a lanzar el asistente (menú 2.1, acceso de red) para que el certificado cubra también esta dirección, luego repite
   el emparejamiento de la aplicación (menú 4.1).
4. En el teléfono, en 4G, VPN activa: abre la misma página `https://<direccion-de-la-estacion>:8443`.

En Android, solo puede estar activa una VPN a la vez. Con **Android Auto**, haz pasar por el túnel solo la
red de la estación (no todo el tráfico); si no, el coche rechaza el enlace: ajustes detallados en la guía
técnica, sección «Android Auto et VPN».

## 5.3 Opción B: puerto abierto en el router

Reservado a quien conoce su router y los certificados.

1. **Comprueba que es posible**: compara la dirección «WAN» de tu router con la que da un sitio «cuál es mi
   dirección IP». Si son distintas, tu operador comparte tu dirección (CGNAT): no se puede abrir ningún puerto,
   usa una VPN.
2. Un **nombre de dominio** que apunte a tu router (DNS dinámico si la dirección cambia).
3. Un **certificado reconocido**: lo más sencillo es un proxy HTTPS (Caddy) en el PC de la estación, que obtiene y
   renueva solo un certificado Let's Encrypt; la estación sigue entonces escuchando en local. Ejemplo y ajustes en
   la guía técnica, sección «Option B».
4. Redirige en el router el puerto 443 (TCP) hacia el PC de la estación.

> **Seguridad.** Con un puerto abierto, la **contraseña es tu única barrera**: larga y única para cada cuenta.
> La estación frena los intentos (5 fallos por minuto y por origen, 30 por cuarto de hora y por cuenta), pero una
> contraseña robada permite transmitir en tus bandas permitidas. Las seguridades de transmisión siguen activas en todos los
> casos, y el temporizador de transmisión del transceptor (parte 1) también.

## 5.4 Pruebas desde el exterior

Teléfono **en 4G** (Wi-Fi cortado), carga ficticia en el transceptor:

1. La página se abre (opción B: candado sin aviso).
2. Una contraseña errónea se rechaza.
3. La contraseña correcta conecta: frecuencia, S-metro, **audio recibido**.
4. Transmisión con carga ficticia: PTT, luego **STOP**; luego transmisión y paso a modo avión: vuelta a recepción.
5. Si la página se abre pero el audio no se establece: es el UDP el que no pasa (opción B): pasa a la VPN.

En caso de cortes repetidos, el menú 6.4 (calidad de la red) dice qué tramo falla: teléfono, red móvil,
túnel, router o estación.

## 5.5 Opción C: acceso por Internet (rf-diy.com), sin configurar el router

Para quien no quiere ni configurar el router ni instalar una VPN. La **propia** estación abre una conexión saliente
hacia el relé de rf-diy.com; tu teléfono la alcanza en una dirección del tipo
`https://<identificador>.acces.rf-diy.com/` (identificador largo al azar, nunca tu indicativo). El cifrado va de
extremo a extremo con el certificado de la estación: el relé nunca ve el contenido, y la contraseña la sigue
comprobando la estación.

1. Menú 4.7, «Poner en marcha» (o la casilla del asistente, menú 2.1, o de la instalación exprés: sin marcar
   por defecto), y luego reiniciar la estación.
2. El acceso se **solicita**: un minuto después del arranque, menú 4.7, «Solicitar el acceso». El formulario viene
   prerrellenado con tu indicativo, tu locator y tu equipo; añade tu dirección de correo y un comentario si quieres.
   Llega un **código de 6 cifras** a esa dirección (mira también el correo no deseado): escríbelo en el mismo menú
   («Escribir el código recibido»). El administrador de rf-diy.com recibe entonces tu solicitud, con copia para ti.
3. La acepta o la rechaza con un motivo; en ambos casos recibes un correo, y el menú 4.7 muestra la respuesta.
   Aceptada: la estación se inscribe sola y el menú 4.7 muestra su **dirección**; ábrela en el teléfono, en 4G como en
   casa, y conéctate con tu cuenta. Rechazada: puedes responder al correo, o hacer una nueva solicitud 24 horas
   después.
4. Si todas las plazas están ocupadas por ahora (servicio gratuito, número de estaciones limitado), el menú 4.7 lo
   dice: la estación vuelve a pedir plaza sola cada 6 horas.
5. **Aplicación Android**: menú 4.7, «Código QR para la aplicación»; en la aplicación, «Escanear el código QR» en
   la pantalla de estaciones. El código QR da la dirección y la huella de la **clave de la estación**: en cada
   conexión la aplicación comprueba el certificado Y esta clave, de modo que ni siquiera el relé podría hacerse
   pasar por tu estación. Un código QR por cuenta de operador; sin ninguna contraseña. Android Auto funciona igual,
   sin VPN. Un **mensaje del servicio** (mantenimiento, por ejemplo) aparece en el menú 4.7, en la
   página y en la aplicación (banda que se cierra con un toque).
6. Cada día, la estación comprueba en los registros públicos de certificados (Certificate Transparency) que no se
   ha emitido ningún certificado a su nombre para una clave distinta de la suya. Si es así, el acceso por Internet
   queda CERRADO, sale una alerta (si las alertas en el teléfono están configuradas, menú 3.5) y el menú 4.7 lo
   explica; la
   estación avisa también al servicio rf-diy.com, confírmaselo a su administrador; la opción 7 reabre el acceso solo si es una antigua clave de
   esta estación.

Tus datos (dirección de correo, indicativo, locator, equipo, comentario) los guarda rf-diy.com mientras la estación
esté inscrita; una estación que no se ha conectado desde hace 60 días recibe un aviso por correo, y se retira a los
90 días.

Límites: **solo operadores** (una cuenta de visitante se rechaza por este camino: visitantes por el router o una
VPN); la consola en la red (menú 4.6) nunca pasa por él. «Darse de baja» (menú 4.7) retira la estación del relé y
borra sus claves; una nueva inscripción dará una nueva dirección. Las pruebas de 5.4 también valen aquí.
