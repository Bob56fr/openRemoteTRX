# 2. Instalar a estação

A instalação nunca comanda o transceptor: ele pode ficar ligado e conectado. Escolha o seu sistema nas abas abaixo;
a escolha vale para a página inteira. No final, o **openRemoteTRX Console** abre e oferece o assistente de
configuração: é a parte 3.

<!-- onglets -->
#### Debian

**Debian 12 ou 13, com ambiente gráfico.**

1. Baixe `trx-remote-debian-X.Y.Z.zip` (parte 0) em **Downloads**, clique com o botão direito > “Extrair aqui”.
2. Na pasta criada: clique com o botão direito numa área vazia > “Abrir no terminal” e depois:

   ```
   sudo bash install.sh
   ```

   A senha da sua sessão é pedida (nada aparece enquanto você digita: é normal). O script instala o Hamlib, o
   Python, os módulos, a conta de serviço e os serviços da estação.
3. No final, **saia da sessão e entre de novo** (as permissões da sua conta mudam).
4. Abra o **openRemoteTRX Console** pelo menu de aplicativos (ou digite `trx-console` num terminal).

**Hamlib e transceptores recentes.** O Debian 13 traz o Hamlib 4.6, que não conhece os transceptores recentes
(IC-7300MK2…): o `install.sh` instala sozinho a versão 4.7 dos **backports oficiais** do Debian. No Debian 12, se o
seu transceptor não aparecer em `rigctl -l`, a instalação avisa: execute então `sudo bash compiler-hamlib.sh` na
mesma pasta (compilação do Hamlib mais recente, 10 a 30 minutos).

**Sem ambiente gráfico (servidor)**, tudo é feito por SSH: copie o zip e depois

```
unzip -q trx-remote-debian-*.zip && cd trx-remote-debian-*/ && sudo bash install.sh
```

feche a conexão SSH, conecte-se de novo e digite `trx-console`.

#### Raspberry Pi

**Raspberry Pi 4 ou 5, Raspberry Pi OS 64 bits.** O Pi usa o **mesmo pacote** que o Debian.

> **O Pi como estação.** Já está em uso na casa de um beta tester, mas a carga dele ainda não foi medida com tudo
> funcionando (receptor SDR, FreeDV, vários visitantes): comece pelas funções básicas. Um Pi 3 ou mais antigo é
> lento demais para o áudio ao vivo.

**O hardware.**

| Item | Recomendação |
|---|---|
| O Pi | Pi 4 com **4 GB** (2 GB no mínimo) ou Pi 5 |
| Fonte | a fonte **oficial** (Pi 4: USB-C 5,1 V 3 A; Pi 5: 5 V 5 A). Um carregador de celular provoca subtensão: o Pi fica lento e o USB do transceptor cai |
| Refrigeração | dissipador com ventoinha ou gabinete ventilado: sem isso, o Pi fica lento por volta de 80 °C |
| Armazenamento | cartão SD 32 GB “High Endurance” classe A2 ou, melhor, um **SSD em USB 3** (o Pi dá boot nele, e ele dura mais que um cartão que grava dia e noite) |
| Rede | cabo Ethernet recomendado; o Wi-Fi funciona, com mais quedas de áudio |

**1. Preparar o cartão**, no seu PC, com o **Raspberry Pi Imager** (raspberrypi.com/software):

1. Dispositivo: o seu modelo de Pi. Sistema: **Raspberry Pi OS (64-bit)** se uma tela ficar conectada; senão
   *Raspberry Pi OS (other)* > **Raspberry Pi OS Lite (64-bit)**, sem ambiente gráfico, tudo será feito pelo seu PC.
2. Personalização, **antes** de gravar o cartão: um nome (por exemplo `trx-pi`), uma conta e a sua **senha**
   (indispensável para instalar), o fuso horário e o teclado, o Wi-Fi só se não houver cabo, e o **SSH
   ativado** (de preferência com chave pública).
3. Grave o cartão, coloque-o no Pi, conecte a rede, o transceptor e depois a fonte. O primeiro boot leva
   2 a 3 minutos (o Pi reinicia sozinho uma vez).
4. Encontre o endereço do Pi na lista de dispositivos do seu roteador e **reserve-o** (reserva DHCP, parte 4.1).

**2. Atualizar o sistema**, num terminal do Pi (com ambiente gráfico) ou pelo seu PC (sem ambiente gráfico:
`ssh -l <conta> <endereco-do-pi>`):

```
sudo apt update && sudo apt full-upgrade -y && sudo reboot
```

**3. Instalar a estação.**

- **Com ambiente gráfico**: exatamente como no Debian (aba Debian): zip baixado e extraído, `sudo bash install.sh`
  num terminal aberto na pasta, depois sair da sessão e entrar de novo.
- **Sem ambiente gráfico**, pelo seu PC (PowerShell no Windows, terminal no Linux ou macOS), na pasta do zip
  baixado:

  ```
  scp -o User=<conta> trx-remote-debian-X.Y.Z.zip <endereco-do-pi>:
  ssh -t -l <conta> <endereco-do-pi>
  ```

  depois, no Pi:

  ```
  sudo apt install -y unzip
  unzip -q trx-remote-debian-X.Y.Z.zip && cd trx-remote-debian-X.Y.Z && sudo bash install.sh
  ```

  No final, digite `exit` e conecte-se de novo (`ssh -t -l <conta> <endereco-do-pi>`): as permissões da sua conta
  mudaram. Depois, `trx-console`.

**O que a instalação faz a mais num Pi.**

- Ela mostra o modelo e avisa se o Pi é antigo demais, se a memória é pequena demais ou se há **subtensão** (fonte
  fraca demais): corrija antes de continuar.
- O Raspberry Pi OS 13 traz o Hamlib 4.6: ela instala o 4.7 dos backports oficiais do Debian (transceptores recentes
  como o IC-7300MK2). No Raspberry Pi OS 12, se o seu transceptor não aparecer em `rigctl -l`:
  `sudo bash compiler-hamlib.sh` (de 10 a 30 minutos num Pi).
- Ela ativa o **watchdog de hardware** do Pi: se o sistema travar por mais de 15 segundos, o Pi reinicia sozinho,
  e a estação volta em recepção.
- Com ambiente gráfico, ela adiciona a fonte dos ícones do openRemoteTRX Console.

**4. Verificar a alimentação e a temperatura**, depois de alguns minutos de funcionamento:

```
vcgencmd get_throttled; vcgencmd measure_temp
```

Esperado: `throttled=0x0` e menos de 70 °C. Qualquer outro valor de `throttled` = fonte fraca demais ou
superaquecimento: troque a fonte ou adicione uma ventoinha. Com a estação funcionando, o supervisor dela vai
enviar um alerta (parte 6) se o Pi ficar lento ou se a memória ou o disco estiverem enchendo.

<details>
<summary>Trabalhar sem tela no dia a dia</summary>

- **openRemoteTRX Console por SSH**: `ssh -t -l <conta> <endereco-do-pi> trx-console` (o `-t` é indispensável:
  o console faz perguntas). O Windows Terminal mostra bem as molduras, as cores e o QR code do menu 4.1.
- **Mais confortável: o console no navegador.** Uma vez, menu **4.6** (parte 7.5); depois
  `https://<endereco-do-pi>:8444/` pelo PC, pelo tablet ou pelo celular, sem SSH.
- **Painel**: `ssh -t -l <conta> <endereco-do-pi> trx-monitor`, ou o painel dos sinais vitais
  no navegador (parte 7.1).
- **Desligar o Pi**: `sudo poweroff`, depois espere o LED verde parar de piscar antes de cortar
  a alimentação (um corte brusco pode danificar o cartão SD).

</details>

#### Windows

**Windows 10 ou 11, 64 bits.**

**O mais simples: o instalador EXE** (`openRemoteTRX-Setup-X.Y.Z.exe`, um único arquivo: estação, Python,
Hamlib 64 bits e configurações do Windows). Leia primeiro a página de download dele, que mostra o que responder ao
Windows (“O Windows protegeu o computador”, Controle Inteligente de Aplicativos, impressão digital SHA-256): https://bob56fr.github.io/openRemoteTRX/telecharger/en/
Execute-o, aceite o pedido de administrador e deixe as caixas marcadas (rede privada, sem suspensão na
tomada, inicialização da estação). Com o transceptor ligado e conectado, a página de instalação abre no final no
navegador. Se nenhum transceptor for encontrado, ela avisa que falta um driver USB ou que ele é antigo demais
(Icom: 1.80 ou mais recente) com a página do fabricante. Abaixo, “Verificações do computador” diz se a estação está
pronta para a rede local (programa de rádio aberto, firewall, disco, Hamlib…) e o que corrigir. Depois, só faltam as configurações de som abaixo (item 5, microfone e placa de som).
Ele se recusa a instalar por cima de uma estação instalada com o zip.

**Com o zip** (instalação manual):

1. Instale o **Hamlib 64 bits** (`hamlib-w64-X.Y.Z.exe`, versão **4.7** ou mais recente: os transceptores recentes
   como o IC-7300MK2 não existem antes) a partir de https://github.com/Hamlib/Hamlib/releases, na pasta sugerida.
2. Copie `trx-remote-windows-X.Y.Z.zip` para o PC. Botão direito > Propriedades > marque **Desbloquear** > OK.
3. Botão direito > Extrair tudo e depois clique duas vezes em **`installer.cmd`**. Se o Windows mostrar “O Windows
   protegeu o computador”: Mais informações > Executar assim mesmo.
4. Aceite o pedido de administrador e responda às perguntas (o Python é instalado se estiver faltando, com a sua
   autorização).
5. Configurações indispensáveis do Windows:
   - rede de casa no perfil **Privado** (o firewall só abre a estação nas redes privadas);
   - **suspensão e hibernação desativadas** (Configurações > Sistema > Energia);
   - *Configurações > Privacidade > Microfone*: acesso permitido aos aplicativos da área de trabalho (senão o áudio
     recebido do transceptor é silêncio);
   - placa de som do transceptor (*Configurações > Sistema > Som*, saída “Alto-falantes” do transceptor): **volume em
     100**, **aprimoramentos de áudio desativados**, formato 16 bits 48000 Hz; o nível de transmissão se ajusta no
     transceptor (Icom: USB MOD Level). Um volume reduzido (38 visto num PC) dá uma transmissão sem potência. O nome
     dela (“2- USB Audio Device”…) muda se o cabo do transceptor passar para outra porta USB: refaça então o
     menu 2.6.

O manual completo (`notice-windows.html`) está no pacote.

**openRemoteTRX Console no Windows.** A instalação cria **um único atalho**: menu Iniciar >
**openRemoteTRX**. Ele abre o openRemoteTRX Console, com os mesmos menus numerados que no Debian: este guia
vale do mesmo jeito (1.1 start (iniciar), 2.1 configuration (configuração), 6.1 diagnostic (diagnóstico)…). Diferenças:

- **Atualizações** (menus 7.1 a 7.3): no Windows, extraia o novo zip e execute o `installer.cmd` dele; a
  configuração é mantida. Voltar atrás: execute de novo o `installer.cmd` da versão antiga. Instalado pelo EXE:
  execute o instalador EXE mais recente (a estação é parada de forma limpa, nunca durante uma transmissão).
- **Indicador perto do relógio**: menu 8.4 (iniciá-lo, ou iniciá-lo a cada abertura de sessão).
- **Desinstalar**: Configurações > Aplicativos > **openRemoteTRX** > Desinstalar (a configuração é mantida, a menos
  que você peça para apagá-la).
- A configuração fica em `C:\ProgramData\trx-remote\station.toml`; os comandos (`trx-console`, `trx-setup`,
  `trx-monitor`…) também podem ser executados num terminal aberto **depois** da instalação.
<!-- /onglets -->
