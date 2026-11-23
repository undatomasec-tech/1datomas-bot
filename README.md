# 1Dato+ Bot — Fábrica automática de shorts

Pipeline que cada día toma un guion de la cola, genera la voz, ensambla el video
vertical con clips de stock y subtítulos, y lo publica en YouTube Shorts. Corre en
GitHub Actions: cero servidores, cero PC prendida. Facebook y TikTok se publican
con un botón de Telegram desde un bot local en tu PC (ver sección más abajo).

## Arquitectura

```
GitHub Actions (disparado por 5 cronjobs externos en cron-job.org: 8:00, 10:00, 12:00, 17:00, 20:00 Ecuador)
  └─ main.py
      ├─ queue.json ........... siguiente guion pendiente
      ├─ tts.py ............... voz es-MX + subtítulos SRT (edge-tts, con respaldo a Kokoro si falla)
      ├─ build_video.py ....... clips Pexels + FFmpeg -> 1080x1920 con subtítulos y marca de agua
      ├─ upload_youtube.py .... YouTube Data API v3 (oficial) -- esto es lo único 100% automático
      └─ send_telegram.py ..... manda el video a Telegram con botones Facebook/TikTok

PC local (bot persistente, python src/telegram_bot_poll.py --loop)
  └─ telegram_bot_poll.py .... escucha los botones y publica a mano-asistido:
      ├─ upload_facebook.py ... Graph API reels (oficial, alcance restringido hasta pasar App Review)
      └─ upload_tiktok.py ..... Content Posting API, sube a la bandeja de BORRADORES
                                 (toca "Publicar" en la app, ~15s; evita la auditoría de TikTok)

generate_scripts.py (semanal, manual) -> guiones nuevos con la API de Claude (o pedidos en el chat, gratis)
```

**Nota sobre el cron**: el `schedule` nativo de GitHub Actions resultó poco confiable
en esta cuenta (tardaba horas en dispararse). Los 5 horarios diarios los maneja
cron-job.org llamando a la API de `workflow_dispatch` — más info en la sección
"Cron externo" más abajo.

**Nota sobre la voz**: edge-tts es un servicio no oficial (usa la voz de lectura
de Microsoft Edge), así que de vez en cuando Microsoft cambia algo y empieza a
devolver error 403 por un tiempo (pasó en oct-2026, ver
[rany2/edge-tts#490](https://github.com/rany2/edge-tts/issues/490)). Para no
depender de un solo punto de falla, `tts.py` cae automáticamente a **Kokoro**
(motor local, sin servicio externo, voz "Alex") si edge-tts falla — ver la
sección "Voz de respaldo (Kokoro)" más abajo.

## Costos mensuales

| Componente | Costo |
|---|---|
| edge-tts (voz) + Kokoro (respaldo) | $0 |
| Pexels (clips) | $0 |
| YouTube API | $0 |
| Facebook Graph API | $0 |
| GitHub Actions | $0 (plan gratuito sobra) |
| API de Claude (guiones) | ~$0.20/mes |

## Setup local (primera vez, ~1 hora)

1. **Requisitos**: Python 3.11+, FFmpeg en el PATH (`winget install ffmpeg` en Windows).
2. `pip install -r requirements.txt`
3. Copia `.env.example` a `.env` y completa las claves (ver abajo cómo obtener cada una).
4. Prueba sin publicar: `python src/main.py --solo-video` -> revisa `output/001.mp4`.
5. Prueba publicando: `python src/main.py` (la primera vez YouTube abre el navegador
   para autorizar; usa la cuenta de Google del canal; se crea `token.json`).

## Claves necesarias

- **PEXELS_API_KEY**: pexels.com/api -> registro gratis -> copiar key. (2 min)
- **ANTHROPIC_API_KEY**: console.anthropic.com -> API Keys. Carga $5 de crédito, dura meses. (5 min)
- **YouTube**: console.cloud.google.com -> proyecto nuevo -> habilitar "YouTube Data API v3"
  -> pantalla de consentimiento OAuth (Externo, tu Gmail como test user) -> credencial
  "OAuth client ID" tipo Desktop -> descargar como `client_secrets.json` en la raíz. (15 min)
- **Facebook** (en pausa, ver sección "Facebook" más abajo): developers.facebook.com -> app tipo
  Business -> Graph API Explorer -> Page Access Token con permisos pages_manage_posts +
  pages_read_engagement -> intercambiar por token de larga duración. FB_PAGE_ID está en
  la info de tu página. (15 min)
- **Telegram**: habla con @BotFather en Telegram, `/newbot`, copia el token. Tu chat ID
  se obtiene mandándole un mensaje a tu bot y consultando `api.telegram.org/bot<TOKEN>/getUpdates`.

## Pasar a automático (GitHub Actions)

1. Crea un repo PRIVADO en GitHub y sube este proyecto.
2. En el repo: Settings -> Secrets and variables -> Actions -> agrega:
   `PEXELS_API_KEY`, `YT_CLIENT_SECRETS` (contenido de client_secrets.json),
   `YT_TOKEN` (contenido de token.json), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
   (`ANTHROPIC_API_KEY`, `FB_PAGE_ID`, `FB_PAGE_TOKEN` solo si reactivas esas partes.)
3. Configura 5 cronjobs en cron-job.org (gratis) que hagan `POST` a
   `https://api.github.com/repos/<usuario>/<repo>/actions/workflows/daily.yml/dispatches`
   con header `Authorization: Bearer <personal access token con permiso Actions: Read and write>`
   y body `{"ref":"master"}`, a las 8:00, 10:00, 12:00, 17:00 y 20:00 (Ecuador). El `schedule`
   nativo de GitHub Actions no se usa (ver nota arriba).
4. Listo: cada corrida produce el video, lo publica en YouTube, y te lo manda por
   Telegram con botones para publicar en Facebook y/o TikTok (ver sección más abajo).
   Los guiones nuevos se piden manualmente (en el chat con Claude, o corriendo `generate_scripts.py` si tienes
   la API key de Anthropic).

## Facebook y TikTok: publicar con un botón de Telegram

`main.py` publica en YouTube automático y manda el video a tu Telegram con tres
botones: **📘 Facebook**, **🎵 TikTok** y **✅ Publicar en las dos**. Al tocar uno,
el bot local (`src/telegram_bot_poll.py`) lo publica por API:

- **Facebook**: se publica como Reel en la página 1Dato+ vía Graph API
  (`upload_facebook.py`).
- **TikTok**: llega a la bandeja de **borradores** de la app (`upload_tiktok.py`,
  Content Posting API, modo Upload) — el bot te manda el texto por Telegram
  para pegarlo, abres la app y tocas Publicar (~15s).

**Correrlo**: deja esto abierto en una terminal de tu PC (requiere `git` configurado
en el repo, para sincronizar qué ya se publicó):

```
python src/telegram_bot_poll.py --loop
```

Antes corría como un workflow de GitHub Actions disparado cada pocos minutos por un
cronjob externo (`telegram_bot.yml`); se retiró a favor de este bot local — si usabas
ese cronjob en cron-job.org, bórralo o desactívalo para que no compita con el bot local.

**Setup de Facebook** (ya hecho, en pausa por App Review): developers.facebook.com ->
app tipo Business -> Graph API Explorer -> Page Access Token con permisos
`pages_manage_posts` + `pages_read_engagement` -> intercambiar por token de larga
duración -> `FB_PAGE_ID`/`FB_PAGE_TOKEN` en `.env`.

**Nota honesta sobre Facebook**: mientras la app no pase la revisión/App Review de
Meta (verificación de negocio + política de privacidad + video de demostración; tarda
de días a semanas), los reels publicados por API quedan técnicamente públicos pero
Meta restringe su alcance real a solo los administradores del app/página — nadie más
los ve, aunque digan "público". Lo confirmamos comparando un reel subido a mano (sí se
veía para terceros) contra uno subido por API (no se veía).

**Setup de TikTok** (una sola vez, ~15 min, sin auditoría gracias al Sandbox):
1. Política de privacidad publicada con enlace público (p. ej. Google Docs ->
   Publicar en la Web).
2. developers.tiktok.com -> app tipo "Other" (no "Mini game") -> productos
   "Login Kit" (Redirect URI = ese enlace) + "Content Posting API" (Direct Post
   apagado) -> modo Sandbox -> Target Users -> agrega la cuenta de TikTok de 1DatoMas.
3. Credenciales del **Sandbox** a `.env`: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`,
   `TIKTOK_REDIRECT_URI`.
4. `python src/upload_tiktok.py --autorizar` (una vez; el token se renueva solo
   durante 1 año).

**Para que el bot local pueda descargar los shorts del día** (se renderizan en la
nube vía `daily.yml`, no en tu PC): agrega a `.env` un `GITHUB_TOKEN` (personal access
token con permiso "Actions: Read-only") y `GITHUB_REPOSITORY`. El artifact del video
dura 1 día — toca el botón dentro de ese plazo o hay que re-renderizar. Si el video es
de un render local (p. ej. uno largo producido a mano), el bot lo toma directo de
`output/` y no necesita nada de esto.

## Mantenimiento semanal (10 min, domingo)

1. El workflow "Guiones semanales 1Dato+" corre solo los domingos (o dispáralo manual
   desde Actions, o corre `python src/generate_scripts.py` local).
2. Abre `data/queue.json` y LEE los ~21 guiones nuevos: verifica que los datos sean
   ciertos (la IA puede equivocarse) y corrige o borra el que no te convenza.
   Publicar datos falsos mata el canal. Este es tu único trabajo real.

## Efectos visuales (Shorts y videos largos)

### Lote editorial de crecimiento · octubre 2026

El primer lote nuevo tiene seis Shorts y un largo alrededor de preguntas concretas,
con fuentes científicas, diagramas propios y miniatura elegida por el editor.
[Abrir la revisión local](reports/piloto-2026-10-16/index.html) ·
[guiones y fuentes](reports/piloto-2026-10-16/Guiones.md) ·
[lanzamiento y medición](reports/piloto-2026-10-16/Lanzamiento.md).

Los borradores están separados en `data/pilotos/2026-10-16/`. No se han añadido a
las colas activas ni se ha cambiado el cron externo. `src/pilot.py --render todos`
produce sin publicar; necesita el material que prepara `src/preparar_piloto.py`
y `Pillow` de `requirements-pilot.txt`, además de las dependencias habituales.
Los segmentos admiten `archivo_local` dentro de `assets/` para usar material
editorial concreto. Si ese archivo falta, el render se detiene y permite corregirlo.

Todo está en `src/fx.py` (efectos) y `src/media.py` (imágenes reales):
- **Subtítulos karaoke** (ASS): grupos de 2-3 palabras, la palabra que se dice se resalta en
  amarillo. Gancho animado arriba los primeros 3 s y CTA escrito los últimos 2 s (sin audio,
  para no romper el loop). Barra de progreso amarilla arriba.
- **Zoom continuo** en cada corte (acerca/aleja alternando), gradación de color y viñeta.
  Si el ffmpeg del equipo no soporta el zoom, el render reintenta sin él; si falla todo,
  aviso por Telegram.
- **Imágenes reales del tema**: un segmento del guion puede llevar `"imagen": "wiki:Voynich manuscript"`
  o `"nasa:black hole"`. Solo se aceptan imágenes de Wikimedia Commons en dominio público/CC0 y
  cuyo título/descripción contenga los términos buscados (si no hay, se usa Pexels; jamás una
  imagen sin relación). La imagen va completa sobre su propio fondo difuminado. Wikimedia limita
  las ráfagas (HTTP 429): hay pausa entre descargas, caché y corte automático. NASA avisa que
  algunas fotos de terceros pueden tener restricciones: mira el video antes de publicar.
- **Música de fondo (opcional)**: pon pistas **libres de derechos** (p. ej. YouTube Studio ->
  Biblioteca de audio) en `assets/music/` (mp3/wav/m4a). Se elige una por video y baja sola cuando
  habla la voz. Sin pistas, no se añade música. No incluí ninguna: no puedo escucharlas ni licenciarlas.
- La fuente Poppins está en `assets/fonts/` (se pasa con `fontsdir`): mismo resultado en tu PC y en GitHub.

## Experimento de temas y monitoreo (a diario)

Desde el 2026-09-23 el experimento compara **formatos** (el campo `tema` de cada guion es el formato), rotando
por los 3 horarios (12:00 / 17:00 / 20:00): `animales` (control: dato suelto de ~25 s, lo que hacíamos), `listas`
(comparación con números que termina en pregunta para comentar), `trucos` (algo que el espectador prueba), `narradas`
(relato con humor de 60-80 s) e `historias` (historia real de un animal con suspense). `mascotas`, `cuerpo`,
`que_pasaria`, `psicologia` y `misterio` quedaron de reserva.

**Por qué (vidIQ vía ChatGPT, 23-sep-2026, top 15 Shorts en español de curiosidades, 2,2-7,7 M de vistas):** 8 son de
animales/mascotas y 4 de "cosas raras del cuerpo". Los formatos reales detrás: Meowrld (7,2 M de suscriptores, 62-73 s)
= historias personales ANIMADAS; Cocodrilo Jack (41 k suscriptores; recientes 150-195 k; 112-157 s) = relato con humor
sobre VIDEO REAL del animal con titular en pantalla; Sr. Huesitos (38 s) = lista comparativa con pregunta final;
YOSOYBORJAB (47 s) = trucos interactivos. Ojo: los éxitos son picos (un canal de 3,4 M rinde ~50 k de media), y lo que
NO podemos igualar es el video real/animación: el stock gratuito falla con animales raros, por eso los guiones piden
`"imagen": "wiki:..."` (fotos/ilustraciones de dominio público) y los clips de Pexels pasan un filtro de seguridad
de marca (`CLIPS_VETADOS`). Los videos de >14 cortes se renderizan corte a corte (memoria).

**Monitor:** `python src/monitor.py` -> tabla por tema y por tipo de gancho + `data/reporte.md`.
Setup de 2 minutos en `.env`:
- `YT_API_KEY`: console.cloud.google.com (mismo proyecto de YouTube) -> APIs y servicios ->
  Credenciales -> Crear credenciales -> Clave de API -> restringirla a "YouTube Data API v3".
- `YT_CHANNEL_ID`: en YouTube Studio, la parte de la URL que empieza con `UC...`.

**Reglas de decisión** (las aplica el propio monitor): solo se comparan videos con >= 24 h y hace
falta n >= 3 por tema. Tema con >= 1,5x las vistas medias del control -> ESCALAR; <= 0,6x ->
DESCARTAR; en medio -> seguir probando. Con ~1.000 vistas por video el ruido es grande: una
diferencia chica (menos de 1,5x) no prueba nada. Ojo con dos sesgos: `misterio` tiene los peores
clips de stock (Pexels casi no tiene material histórico) y las vistas de Shorts incluyen los
"deslizados" (retención real solo está en Studio).

**Lo que la API pública NO da:** retención (tiempo medio de vista) ni suscriptores por video.
Mira en Studio, por Short, "Se quedó a ver" y "Suscriptores ganados" en los 2 mejores y 2 peores
de cada tema. Para automatizarlo hay que añadir los permisos `youtube.readonly` y
`yt-analytics.readonly` al token (se puede hacer en la próxima renovación semanal del token) y
activar "YouTube Analytics API" en el proyecto.

## Video largo semanal (el camino real a monetizar)

Las horas de reproducción de los Shorts **no cuentan** para las 4.000 horas de monetización
(solo cuentan las de videos largos); por Shorts el camino es 1.000 suscriptores + 10 M de
vistas en 90 días (20 M desde el 1-feb-2027). Un video largo de ~5 min con ~3 min de
retención promedio necesita ~80.000 vistas para llegar a 4.000 horas. Por eso hay un segundo
pipeline, pensado como embudo: **los Shorts atraen, el video largo convierte**.

- Guiones: `data/long_queue.json` (compilaciones de 8 datos con cuenta regresiva y el mejor
  dato al final). Se escriben a mano / en el chat, igual que los guiones de Shorts. **Verifica
  los datos antes de publicar.**
- Pipeline: `src/main_long.py` -> `src/build_long.py` (16:9, 1920x1080, miniatura automática
  1280x720) -> `upload_youtube.py` (`short=False`, con miniatura).
- Workflow: `.github/workflows/long.yml`. **Programado martes y sábado 18:00 Ecuador, en público** (2 por semana:
  el criterio es empezar con 2 y subir a 3-4 si tras ~3 semanas promedian unas 300 vistas en 7 días y >35-40 % de retención).
  A mano desde Actions sale no listado. Hay que mantener la cola `data/long_queue.json` con 2 guiones nuevos por semana,
  con los datos verificados.
- Probar sin publicar: `python src/main_long.py --solo-video`.
- **Visibilidad:** el workflow pide `privacidad` (por defecto `unlisted`): se sube como "no listado", lo revisas en Studio y lo
  pasas a Público a mano. Si lo disparas desde cron-job.org sin ese campo también queda no listado; para publicar directo
  envía `{"ref":"master","inputs":{"privacidad":"public"}}`.
- **Paso manual tras cada publicación** (no existe API): en YouTube Studio abre 3 a 5 Shorts
  del mismo tema -> "Video relacionado" -> elige el video largo. Requiere funciones avanzadas
  (verificación por teléfono) en el canal. El bot te avisa por Telegram cuando sube uno.
- La miniatura personalizada también requiere canal verificado; si falla, el video se
  publica igual con la miniatura automática de YouTube.

## Aviso importante sobre el token de Facebook

El Page Token de larga duración expira cada ~60 días. Ponte un recordatorio para
renovarlo (5 min) o implementa la renovación automática más adelante.

## Aviso de guiones por agotarse
`src/revisar_colas.py` corre a diario (monitor.yml) y avisa por Telegram cuando quedan <=12 guiones de Shorts (~4 dias) o <=2 largos (~1 semana); urgente a <=6 / <=1. Los guiones los redacta y verifica Claude en el chat.

## Voz de respaldo (Kokoro)

`tts.py` intenta primero con edge-tts (gratis, buena calidad, pero es un servicio
no oficial que depende de que Microsoft no le cambie nada). Si falla por
cualquier motivo, cae automáticamente a **Kokoro**, un motor de voz que corre
local dentro del runner de GitHub Actions, sin depender de ningún servicio
externo — la misma voz "Alex" que ya se usa en el otro proyecto de generación
de video.

- Voz usada: `em_alex`, de [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)
  (modelo de 82M de parámetros, liviano).
- El modelo se descarga la primera vez que hace falta (no en cada corrida) y
  queda cacheado en GitHub Actions (`actions/cache`, clave `kokoro-voice-es-v1`).
- Kokoro no da tiempos por palabra en español (esa función solo existe para
  inglés), así que `tts.py` sintetiza oración por oración (voz natural, con
  entonación real) y reparte el tiempo de cada palabra proporcionalmente a su
  largo dentro de la duración real medida de esa oración — una aproximación,
  pero mucho mejor que sintetizar palabra por palabra (que suena cortado).
- **Es notablemente más lento que edge-tts en CPU** (~2x la duración del
  audio resultante: un short de 45-60 s puede tardar 1.5-2 min extra en
  generarse). No hay límite de tiempo que lo corte (GitHub Actions permite
  corridas de hasta 6 horas), solo tarda más mientras dure la falla de
  edge-tts.
- No hace falta hacer nada manual: si ves en los logs `[tts] (kokoro) ...` en
  vez de `[tts] (edge-tts) ...`, significa que se usó el respaldo esa vez.
