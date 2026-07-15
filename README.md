# 1Dato+ Bot — Fábrica automática de shorts

Pipeline que cada día toma un guion de la cola, genera la voz, ensambla el video
vertical con clips de stock y subtítulos, y lo publica en YouTube Shorts y Facebook Reels.
Corre solo en GitHub Actions: cero servidores, cero intervención manual.

## Arquitectura

```
GitHub Actions (cron 3x/dia: 12:00, 17:00, 20:00 Ecuador)
  └─ main.py
      ├─ queue.json ........... siguiente guion pendiente
      ├─ tts.py ............... voz es-MX + subtítulos SRT (edge-tts, GRATIS)
      ├─ build_video.py ....... clips Pexels + FFmpeg -> 1080x1920 con subtítulos y marca de agua
      ├─ upload_youtube.py .... YouTube Data API v3 (oficial)
      └─ upload_facebook.py ... Graph API reels (oficial)

generate_scripts.py (semanal, manual o programado) -> 7 guiones nuevos con la API de Claude
```

## Costos mensuales

| Componente | Costo |
|---|---|
| edge-tts (voz) | $0 |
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
- **Facebook** (cuando la página exista): developers.facebook.com -> app tipo Business ->
  Graph API Explorer -> Page Access Token con permisos pages_manage_posts + publish_video ->
  intercambiar por token de larga duración. FB_PAGE_ID está en la info de tu página. (15 min)

## Pasar a automático (GitHub Actions)

1. Crea un repo PRIVADO en GitHub y sube este proyecto.
2. En el repo: Settings -> Secrets and variables -> Actions -> agrega:
   `PEXELS_API_KEY`, `ANTHROPIC_API_KEY`, `FB_PAGE_ID`, `FB_PAGE_TOKEN`,
   `YT_CLIENT_SECRETS` (el contenido del client_secrets.json),
   `YT_TOKEN` (el contenido del token.json generado en tu prueba local).
3. Listo: cada día a las 12:00, 17:00 y 20:00 (Ecuador) se publica un video solo.
   Los guiones nuevos se generan automáticamente cada domingo (workflow "Guiones
   semanales 1Dato+"), o manualmente desde la pestaña Actions -> Run workflow.

## TikTok (nota honesta)

La API oficial de publicación de TikTok exige registrar una app y pasar una auditoría
(días/semanas de espera y requisitos). Opciones, de más simple a más pro:

1. **Semiautomática (recomendada para empezar)**: el video del día queda en `output/`;
   súbelo a TikTok desde el celular en 2 minutos (o desde tiktok.com). Único paso manual.
2. **Programador externo**: conecta TikTok a Metricool o Buffer (planes gratis/baratos)
   y programa desde ahí.
3. **API oficial**: cuando el canal tenga tracción, registra la app en
   developers.tiktok.com (Content Posting API) y agregamos `upload_tiktok.py`.

## Mantenimiento semanal (10 min, domingo)

1. El workflow "Guiones semanales 1Dato+" corre solo los domingos (o dispáralo manual
   desde Actions, o corre `python src/generate_scripts.py` local).
2. Abre `data/queue.json` y LEE los ~21 guiones nuevos: verifica que los datos sean
   ciertos (la IA puede equivocarse) y corrige o borra el que no te convenza.
   Publicar datos falsos mata el canal. Este es tu único trabajo real.

## Aviso importante sobre el token de Facebook

El Page Token de larga duración expira cada ~60 días. Ponte un recordatorio para
renovarlo (5 min) o implementa la renovación automática más adelante.
