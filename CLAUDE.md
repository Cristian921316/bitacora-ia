# MVP Bitácora Residencial por Voz (FastAPI + WebSockets + SQLite)

Construye una aplicación monolítica ultraligera en Python con FastAPI que incluya:
1. **Base de Datos SQLite (`bitacora.db`)**: Con una tabla `accesos` (`id`, `casa`, `nombre_visitante`, `tipo`, `placa`, `observaciones`, `estado`: 'PRE_AUTORIZADO'/'ADENTRO'/'SALIO', `autorizado_por`, `fecha_hora`). Al arrancar, inserta 3 registros de prueba.
2. **Endpoint de IA (`POST /api/procesar-voz`)**: Recibe un archivo de audio (`.webm`/`.wav`), lo transcribe con Whisper (`whisper-1`) y extrae un JSON estructurado con Pydantic permitiendo múltiples visitas en un solo audio (campos: `casa`, `nombre_visitante`, `tipo` [VISITA, DELIVERY, TAXI_UBER, SERVICIO_TECNICO], `placa`, `observaciones`). Guarda en SQLite y hace broadcast por WebSocket.
3. **Gestión de Estados (`POST /api/cambiar-estado/{id}`)**: Permite cambiar el estado de una visita (de PRE_AUTORIZADO a ADENTRO o SALIO) y notifica por WebSocket.
4. **WebSocket (`/ws/bitacora`)**: Canal en tiempo real para empujar actualizaciones a los clientes conectados.
5. **Frontend Integrado (HTML + Tailwind CSS + Vanilla JS)**:
   - `/garita`: Monitor de control de acceso en dos columnas ("Pre-autorizados por llegar" y "Adentro del Conjunto"), con un botón de un clic para dar ingreso/salida y reproducción de un beep por Web Audio API al recibir eventos en tiempo real.
---

# Estado actual del proyecto

Piloto funcional: visitas por voz o texto (web y WhatsApp), garita en tiempo real, visitas sin aviso con autorización
del residente por WhatsApp, reportes en Excel, login con 2 roles y estado de pago por casa.

## Estructura
| Archivo | Para qué |
|---|---|
| `main.py` | Rutas: visitas, residentes, estado de pago, WhatsApp (webhook), pantallas |
| `whatsapp.py` | Conexión directa con Whapi.Cloud: enviar texto, bajar audios y traducir su webhook |
| `parametros.py` | Parámetros que el admin cambia en `/configuracion` (vigencia, control de salidas, tiempo de rechazo) y cálculo de «Vencida» |
| `exportar.py` | Exportar la tabla de residentes a Excel |
| `graficos.py` | Imagen PNG (Pillow) del pastel de pagos que se envía por WhatsApp; sin tildes dentro de la imagen (la fuente no las trae) |
| `cortes.py` | Cortes mensuales de pagos: plantilla, vista previa, aplicar (un solo corte por mes) e historial |
| `util.py` | Utilidades (normalizar celulares) |
| `config.py` | Ajustes desde variables de entorno / `.env` |
| `db.py` | Base de datos portable (SQLAlchemy Core): tablas, helpers y `init_db()` |
| `alembic/` | Migraciones del esquema (`0001` base del piloto, `0002` usuarios/pagos, `0003` configuración, `0004` residentes con id/cédula/celular opcional, `0005` cédula sin unicidad y casa de hasta 200 caracteres, `0006` segundo celular con alias, `0007` estado/evento LLAMADA, `0008` cortes mensuales, `0009` auditoría de búsquedas de garita) |
| `auth.py` | Login, sesiones en BD, roles ADMIN / GUARDIA, gestión de usuarios |
| `realtime.py` | WebSocket; al guardia se le envían solo los campos mínimos |
| `reportes.py` | Reportes (solo ADMIN): pantalla, CSV y Excel |
| `static/` | Pantallas HTML (Tailwind CDN + JS); `static/assets/nav.js` = menú según el rol |
| `scripts/migrar_a_postgres.py` | Copia los datos de SQLite a PostgreSQL |
| `tests/` | 128 pruebas automáticas (`pytest`, SQLite) |

## Cómo correrlo
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # completar OPENAI_API_KEY, ADMIN_USUARIO y ADMIN_PASSWORD (clave temporal)
uvicorn main:app --host 0.0.0.0 --port 8000
```
Entrar a `http://localhost:8000` con el administrador inicial: debe cambiar la clave en su primer ingreso. Luego, en
**Usuarios**, crear las cuentas de los guardias. `ADMIN_USUARIO/ADMIN_PASSWORD` solo se usan si no existe ningún usuario;
después se pueden borrar del `.env`.

Pruebas: `pip install -r requirements-dev.txt && pytest`.

## Roles
- **ADMIN**: menú completo (Garita, Reporte, Residentes, Usuarios, Configuración). Puede hacer excepciones de ingreso.
- **GUARDIA**: solo `/garita`, sin menú. No ve teléfonos, textos de audios, reportes ni estado de pagos.
- Sesión por cookie `HttpOnly` guardada en BD (hash del token); 5 intentos fallidos bloquean 5 min; claves PBKDF2-SHA256.
- Con HTTPS poner `COOKIE_SECURE=1`.

## Estado de pago
- Se guarda **por casa** (tabla `casas`; una casa puede tener varios celulares). Botón Al día / Impago en **Residentes**.
- Con `BLOQUEO_POR_MORA=1` (por defecto) una casa impaga no puede: anunciar visitas por WhatsApp, registrar visitas sin aviso
  ni recibir ingresos. Solo un ADMIN puede forzar un ingreso. Los mensajes al guardia/residente son neutros (no dicen "pago").
- Cada intento bloqueado queda en el reporte, vista **Intentos bloqueados**.
- **Cortes mensuales** (pantalla `/cortes`, solo ADMIN; migración 0008, tablas `cortes` y `corte_casas`): se sube un Excel con SOLO las casas al día
  (columnas Mz, Villa y Dpto opcional; hay plantilla vacía y plantilla con todas las casas). Las que vienen quedan al día y TODAS las demás en impago.
  Flujo: elegir año y mes (se guarda como `Nov2026`) → «Revisar archivo» (vista previa, no guarda nada: cuántas cambian, filas no reconocidas con sugerencia)
  → casilla de confirmación → aplicar. **Cada mes se sube una sola vez** (409 si repite; la corrección es manual en Residentes). Un archivo sin ninguna
  casa reconocida no se aplica. Solo el corte más reciente cambia el estado actual; un mes anterior al último queda solo en el historial.
  Antes de aplicar la app hace un respaldo SQLite en `backups/` junto a la base. Las casas se comparan con `cortes.canon()` (ignora Mz/Villa/BL/DPT, ceros y mayúsculas).
  También acepta el Excel del sistema de facturación (columnas `name` + `codigocliente`: `MZ01.V01`, `MZ18 BL.04-05 DPT.1A`); las filas `LC …` (locales comerciales) se omiten y se listan aparte; las no reconocidas salen con el nombre del archivo para corregirlas o ponerlas al día a mano.
  En «Residentes» el estado de una casa cambiada por corte muestra «Corte Nov2026» como autor.
- Pendiente: historial de quién cambió a mano el estado de cada casa.

## Auditoría, pasteles y nombre «Autorizado» (2026-12-09)
- En pantallas y mensajes el estado interno `PRE_AUTORIZADO` se muestra como **«Autorizado»** (garita, filtro y Excel/CSV del reporte, mensaje de WhatsApp,
  Configuración). El valor guardado en la base y en la API NO cambió (tests y filtros siguen usando `PRE_AUTORIZADO`).
- **Búsquedas de garita** (migración 0009, tabla `busquedas_garita`): cada consulta a `GET /api/casa/residentes` deja fila con guardia, Mz/Villa escritas, casa
  encontrada y resultado (ENCONTRADA / VARIAS / NO_EXISTE / NO_AL_DIA). No guarda nombres ni celulares. Si el mismo guardia busca de nuevo en ≤5 s
  (`VENTANA_BUSQUEDA_SEG`; la garita busca sola al dejar de teclear) se reemplaza la fila anterior. Un fallo al auditar nunca rompe la búsqueda.
  Se ve en Reporte → vista «Búsquedas de garita» (filtros, Excel/CSV, solo ADMIN).
- **Pastel en Reporte**: `/api/reporte` devuelve `graficos` (conteo de TODAS las filas filtradas, no solo las mostradas); la página dibuja un SVG propio con
  selector (visitas: por estado o tipo; movimientos: evento o tipo; bloqueos: motivo; búsquedas: resultado o guardia).
- **Dos reportes por WhatsApp para el administrador** (separados): «reporte/resumen de **garita**» (o «reporte de hoy/ayer/la semana») = SOLO el texto de visitas;
  «reporte/resumen de **pagos**» (también impagos, mora, cartera; o solo «pagos») = SOLO el pastel de casas al día vs impago (imagen por Whapi
  `POST /messages/image`, base64, con cifras en el pie; si la imagen falla llegan las cifras en texto). `resumen.pide_pagos()` se evalúa antes que el periodo.
  Dependencia nueva: Pillow.

## Control de salidas (apagado en el piloto)
- Parámetro `control_salidas` (Configuración, por defecto **No**): la garita solo muestra *Esperando autorización* y *Pre-autorizados
  por llegar*. Al dar ingreso la visita sale de la pantalla; el ingreso queda registrado y el residente recibe su aviso.
- Sin control de salidas, el reporte muestra el estado como «INGRESÓ» (no se sabe si ya se fue). Encendiéndolo vuelven la columna
  «Adentro del Conjunto», el botón de salida y la alerta roja de quienes siguen adentro desde ayer.

## Exportar y editar residentes
- Residentes → **Exportar a Excel** (`GET /api/residentes/exportar.xlsx`, solo ADMIN): toda la tabla (cédula, nombre, casa, estado de pago, celular, celular 2, alias).
  El **importador masivo se quitó** (por ahora no se carga lista por archivo; si se necesita, está en el historial de git: `importar.py`).
- La **pantalla web de residente** (`/residente`) se eliminó: los residentes usan solo WhatsApp.
- **Edición en línea** en Residentes: clic en nombre, cédula, celular o casa; **Enter** guarda, **Esc** cancela, **Tab** pasa al siguiente
  dato de la fila; la celda parpadea en verde (guardado) o rojo (error con el motivo). La casa se edita con dos casillas (Mz y Villa).
  API: `PATCH /api/residentes/{id}` (cambios parciales; el celular se valida y no puede repetirse; vaciarlo lo quita).
- El alta manual también admite celular vacío (se completa luego con un clic).
- **Celular 2 y alias** (migración 0006): cada persona puede tener un segundo WhatsApp (`telefono2`) y cómo llamarlo (`alias2`: «esposa», «hija»…).
  Son la MISMA persona y casa: cualquiera de los dos números anuncia visitas y responde autorizaciones, y la mora bloquea a ambos. Un número no
  puede estar en dos personas ni en las dos columnas (se valida en la app; 409). Importador: columnas opcionales «Celular 2» y «Alias del celular 2»
  (nunca pisa el celular 2 existente ni uno ajeno; avisa). El alias lo ve solo el ADMIN (el guardia nunca ve celulares ni alias).
  Búsquedas por teléfono: usar siempre `con_telefono()` / `telefonos_de()` de `db.py` (cubren las dos columnas).
- Pendiente: unificar `06` con `6` y `12A` con `12-A` (hoy son casas distintas).

## Vigencia de las visitas
- Parámetro `vigencia_horas` (por defecto 12, editable en **Configuración**): una visita PRE_AUTORIZADA o PENDIENTE sin ingresar
  deja de mostrarse en la garita y ya no se puede ingresar pasado ese tiempo desde su registro. Se **calcula al consultar**
  (no hay estado guardado ni tarea programada): cambiar el parámetro aplica a todo al instante. En el reporte sale como «Vencida».
- Quien sigue ADENTRO desde un día anterior se muestra en rojo, arriba y con un contador «desde ayer»; nunca se oculta.
- La garita usa la hora del servidor (`/api/config`) para los «hace N min» y las vigencias, no la del navegador.
- Limitación conocida: «mañana viene X» se vence a las 12 h porque la fecha de la visita no se extrae del mensaje.

## Despliegue (VPS con Docker)
- Guía paso a paso: `docs/DESPLIEGUE.md`. Archivos: `Dockerfile`, `docker-compose.prod.yml`, `deploy/Caddyfile`,
  `.env.prod.example`, `requirements.lock` (versiones exactas probadas; las directas coinciden con las que funcionaron con
  OpenAI real, p. ej. `openai==2.48.0`).
- Stack: Caddy (HTTPS automático) + app (FastAPI + SQLite en el volumen `/data`). WhatsApp va directo a Whapi.Cloud (sin contenedores propios).
  Solo se publican 80/443; el webhook `/api/whatsapp/webhook?token=...` es público (Whapi llama desde internet) y exige `WEBHOOK_TOKEN`; el token se oculta en los registros de acceso.
- Scripts (en el servidor): `scripts/whatsapp.sh` (estado/url/webhook/enviar, para Whapi), `scripts/respaldo.sh`, `scripts/restaurar.sh`.
  Ninguno borra archivos; la restauración usa la API de respaldo de SQLite y guarda antes el estado actual.
- La app corre con `--proxy-headers` (IP real detrás de Caddy, necesaria para el bloqueo de login por IP), un solo proceso,
  usuario sin privilegios y `TZ=America/Guayaquil`.
- Pendiente: compilar Tailwind en vez de usar el CDN; respaldo automático (el script existe, falta activar el cron).

## Base de datos y migración a una más robusta
- Hoy SQLite (`bitacora.db`, modo WAL). Para cambiar de motor basta `DATABASE_URL=postgresql://usuario:clave@servidor:5432/bitacora`:
  el código usa SQLAlchemy Core y el esquema lo crea Alembic (`init_db()` corre en cada arranque).
- Migrar los datos (app detenida, destino vacío):
  `DATABASE_URL=postgresql://... .venv/bin/python scripts/migrar_a_postgres.py --origen sqlite:///bitacora.db`
  Crea el esquema, copia las tablas, deja los contadores de ID y compara los conteos. Probado con una copia de la base real.
- Cambios de esquema futuros: `alembic revision -m "descripcion"` y escribir la migración en `alembic/versions/`.
- Las fechas son texto ISO local del servidor; en Postgres se pueden pasar a `timestamp` con una migración.
- Respaldos del piloto: carpeta `backups/` (ignorada por git). **Aún no hay respaldo automático.**

## Decisiones tomadas
- Extracción con `gpt-4o-mini` (structured outputs, configurable con `EXTRACTION_MODEL`); transcripción con `whisper-1`.
- Estados de una visita: PENDIENTE (sin aviso, espera al residente), PRE_AUTORIZADO, ADENTRO, SALIO, RECHAZADO.
- La garita carga solo lo abierto (pendientes, por llegar, adentro y rechazos de los últimos 30 min); el historial vive en el reporte.
- El micrófono del navegador solo funciona en `localhost` o HTTPS.
- El `.env` y la base nunca se suben al repo.

## Visita sin aviso (garita)
- Es una ayuda para casos fortuitos (el 90 % lo anuncia el residente): hay que saber a QUIÉN se visita. Búsqueda por Mz y Villa tolerante
  (1 = 01, 12A = 12-A). Una casa → sus residentes; sin casa que coincida NO se puede registrar (400); casa no al día → panel rojo
  «El residente de … no está al día en sus pagos. Debe comunicarse con administración» (nunca la visita), sin nombres, envío bloqueado (409
  y queda en «Intentos bloqueados»). «Registrar igual» solo si la casa existe pero nadie tiene celular válido.
  La solicitud va a TODOS los celulares de cada persona elegida (principal y celular 2); responde el primero que conteste. Sin conexión: no deja registrar.
- La visita se guarda con la casa del residente elegido tal como está guardada; `resolver_solicitud` compara la casa sin distinguir mayúsculas.

## Resumen por WhatsApp para administradores
- `ADMIN_TELEFONOS` (.env, coma, ej. `0991234567,0987654321`) = celulares que pueden escribir o enviar nota de voz al número de la bitácora:
  «reporte de hoy / de ayer / de la semana» (o solo «hoy», «ayer», «semana»). Responde solo cifras (visitas, ingresaron, rechazadas,
  sin ingresar, sin aviso en garita, bloqueos, por tipo), sin nombres ni casas. Código: `resumen.py` + intercepción en el webhook.
- Exige palabra de pedido (reporte/resumen/informe/cuántas…) para que «hoy viene Juan» siga siendo un anuncio; un admin que también es
  residente puede seguir anunciando visitas. Un número que no está en la lista nunca recibe el resumen.
- En producción: agregar `ADMIN_TELEFONOS` al `.env` del servidor y `docker compose up -d`.

## Estado de ramas y despliegue (actualizado 2026-11-30)
- **Producción corre la rama `celular2-alias`** (último commit ce25f69, migración 0007, 101 pruebas). Contiene a `whapi-directo` y está
  6+ commits por delante de `main`: **falta PR y merge a `main`** (el repo es PÚBLICO). `serverRun.txt` NUNCA se sube.
- Probado por el usuario en producción (2026-11-23): Whapi, celular 2 + alias, exportar Excel, botón Llamar con auditoría, listas de visitas.
- Dominio propio (el nombre va solo en el `.env` del servidor). Droplet DigitalOcean NYC 4 GB; solo `caddy` + `app`; SQLite en el volumen `app_data`.
- Actualizar: `./scripts/respaldo.sh` → `git pull` → `docker compose up -d --build` → `docker compose ps` y logs → `./scripts/whatsapp.sh estado`.
  Reversa: `git checkout <commit_anterior>` + `docker compose up -d --build`; si hubo migración, restaurar el respaldo previo (`scripts/restaurar.sh`).
- Pendiente: respaldo nocturno con cron (+ copia fuera del servidor), PR a `main`, limpiar imágenes/volúmenes Docker viejos (~2.8 GB) y
  `EVOLUTION_*` del `.env`, borrar `ADMIN_PASSWORD` del `.env`, endurecer SSH, monitor externo de `/salud`, snapshots; ideas: botón Llamar
  por cada número del residente, búsqueda por nombre, fecha de la visita («mañana»), resumen diario automático.

## Entorno local y precauciones
- La base local (`bitacora.db`) tiene la lista REAL (784 residentes, 467 con celular) y, si se vincula WhatsApp en local, necesita un túnel público para el webhook de Whapi (o se prueba con curl):
  NO enviar solicitudes a casas reales; probar con una casa propia (p. ej. Mz 99 Villa 99 con un segundo teléfono).
  Idea sin decidir: lista blanca de números en local.
- Reiniciar el servidor local tras cambios de backend (uvicorn no recarga solo): una pantalla nueva con backend viejo parece «no encuentra».
- La base usa WAL: copiarla con `sqlite3 bitacora.db ".backup 'destino'"`, NO con `cp` (sale desactualizada). Los scripts de producción ya usan la API correcta.
- La lista real mezcla ceros iniciales en Mz/Villa (~40 % de las casas): la búsqueda es tolerante (06 = 6, 12A = 12-A = 12 a).
- Pruebas: `pytest` en SQLite (rápidas). Postgres solo cuando el usuario lo pida.

## Pendientes / ideas
- **Búsqueda por nombre del residente** en visita sin aviso: pospuesta (la lista sería enorme). Diseño hablado: mínimo 3 letras,
  máximo 8 resultados, solo nombres, historial de búsquedas, casa visible junto al nombre.
- Despliegue continuo en 3 etapas (script con reversión, CI en GitHub, CD con aprobación): propuesto, sin elegir.
- Migrar a PostgreSQL administrado DESPUÉS del piloto (solo cuando se pida; scripts y pruebas ya existen).
- Permisos automáticos para técnicos, accesos excepcionales con auditoría, botón de emergencia, subir el corte de pagos,
  modo silencioso y topes de WhatsApp, API oficial de Meta, varios conjuntos, extraer la fecha de la visita («mañana»),
  compilar Tailwind (hoy CDN), respaldo automático activo.
- Safari graba audio en MP4 pero el frontend lo envía como `.webm` (usar Chrome en la pantalla de demostración).

## WhatsApp: del Evolution a Whapi (rama `whapi-directo`, 2026-11-13)
- Evolution/Baileys se quedaba «open» pero sordo tras horas (sin errores en el log; un reinicio no lo arreglaba, solo revincular). Se reemplazó
  por consumo directo de Whapi.Cloud (`whatsapp.py`): sin Evolution, Postgres ni Redis; sin vigilante ni ajustes de instancia.
- Whapi tampoco es la API oficial de Meta (se vincula como dispositivo por QR, igual que WhatsApp Web). Sus reglas: calentar el número,
  abrir WhatsApp en el celular cada 10–12 días (a los 14 se desvincula) y no enviar masivo. Plan de fondo: API oficial (YCloud con coexistencia
  exige WhatsApp Business, verificación del negocio y plantillas para mensajes iniciados por el bot).
- Variables nuevas: `WHAPI_TOKEN`, `WEBHOOK_TOKEN` (en la URL del webhook), opcional `WHAPI_URL`. Quedaron obsoletas `EVOLUTION_*` (se pueden borrar del `.env`).
- Por verificar en la primera prueba real: descarga de audios por `/media/{id}` (si no hay Auto Download), y que `from` traiga el teléfono
  cuando WhatsApp use identificadores `@lid`.

- **Botón «Llamar»** (visita sin aviso): junto a cada residente, abre `wa.me/<celular>` vía `GET /api/residentes/{id}/llamar` (redirección con sesión; el celular no viaja en el JSON de la garita; va al principal, o al celular 2 si es el único; casa con mora = 403). Cada toque deja una fila `estado=LLAMADA` (auditoría: «Se hizo llamada al residente… sin registro de la visita»; un solo registro si el mismo guardia repite en 2 min). No sale en la garita, no cuenta en el resumen de WhatsApp y se ve en Reporte → estado «Llamada sin registro». Migración 0007 reconstruye `accesos`/`movimientos` (el CHECK de la base real no tiene nombre).
- **Listas de visitas**: el prompt exige una visita por cada nombre separado por comas/«y»/líneas (incluida la primera; antes «Viene de visita Kléber, Valentina, Angela» perdía a Kléber y «Karla, William, Carlos» daba 0). Con 2+ visitas el bot responde «Registré N visitas… Si falta alguien, escríbeme solo su nombre».
