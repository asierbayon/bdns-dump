# bdns-dump

Volcado abierto de la **Base de Datos Nacional de Subvenciones (BDNS)** de España,
**solo personas jurídicas**, de 2018 a la actualidad.

Es la continuación del trabajo de [@JaimeObregon](https://github.com/JaimeObregon/subvenciones)
(2022, repositorio archivado) con los datos que el Ministerio de Hacienda publica ahora
por API. Alimenta [Faro](https://github.com/asierbayon/subvenciones), un explorador de
subvenciones con alertas.

## Alcance y privacidad

- **Solo personas jurídicas** (empresas, asociaciones, administraciones, fundaciones…).
- **No se guardan personas físicas.** Desde 2025 la API publica concesiones a particulares
  con el NIF enmascarado (`***1234** NOMBRE APELLIDOS`, millones de filas, por ejemplo el
  descuento de residentes en transporte aéreo). El script las descarta antes de escribir
  nada en disco; solo se cuentan en `data/manifest.json`. También se descartan DNI, NIE
  (X/Y/Z), NIF K/L/M y beneficiarios sin identificador reconocible.
- Un identificador de persona jurídica es letra de entidad (`A-J`, `N`, `P-S`, `U-W`, `I`)
  + 7 dígitos + control. Algunas sociedades civiles y comunidades de bienes llevan en el
  nombre apellidos de sus socios: es lo que publica la BDNS para una entidad con CIF.
- Los datos están sujetos al [aviso legal de la BDNS](https://www.infosubvenciones.es/bdnstrans/GE/es/avisolegal).
  Pueden corregirse o eliminarse en origen con posterioridad.

## Cobertura

| Periodo | Origen | Ficheros |
| --- | --- | --- |
| 2018 – 24/03/2022 | Copia literal de JaimeObregon/subvenciones | `legacy/` (3 ficheros sin cabecera) |
| 01/01/2022 – hoy | API oficial del SNPSAP | `data/concesiones/AAAA-MM.csv.gz` |
| Convocatorias | API oficial (todas, desde 2008) | `data/convocatorias/AAAA.csv.gz` |

La API solo sirve concesiones con fecha de concesión desde el 1 de enero de hace cuatro
años (art. 7.8 RD 130/2019), así que **`legacy/` es irrecuperable de otra forma** para
2018–2021. El solape de 2022 (enero a marzo) se resuelve deduplicando por `id`: la API
trae además las concesiones registradas tarde, que no estaban en el volcado de 2022.

Sin Git LFS. Ningún fichero supera los 80 MB.
`data/manifest.json` recoge por mes: filas de la API, guardadas, descartadas por tipo
(`masked`, `dni`, `nie`, `other`), bytes y SHA-256.

## Formato

CSV UTF-8 comprimido con gzip, **con cabecera**, una fila por concesión, ordenado por `id`.

`data/concesiones/AAAA-MM.csv.gz`:

| Columna | Contenido |
| --- | --- |
| `id` | Identificador numérico de la concesión (único y estable) |
| `codConcesion` | `SB…` (subvención) o `GR…` (garantía) |
| `idConvocatoria`, `numeroConvocatoria` | Id interno y código BDNS de la convocatoria |
| `fechaConcesion`, `fechaAlta` | Fecha de concesión y de registro en la BDNS (`AAAA-MM-DD`) |
| `beneficiario` | Texto original `NIF NOMBRE` |
| `nif`, `nombre` | `beneficiario` ya separado |
| `instrumento` | Subvención, préstamo, garantía… |
| `importe`, `ayudaEquivalente` | En euros |
| `nivel1`, `nivel2`, `nivel3` | Administración (`ESTADO`/`AUTONOMICA`/`LOCAL`/`OTROS`), departamento o territorio, órgano |
| `codigoInvente` | Código del inventario de entes (INVENTE) |
| `idPersona` | Id interno del beneficiario en la BDNS |
| `tieneProyecto` | `1`/`0` |
| `convocatoria`, `descripcionCooficial` | Título de la convocatoria y su versión cooficial |
| `urlBR` | Enlace a las bases reguladoras |

`data/convocatorias/AAAA.csv.gz`: `id, numeroConvocatoria, descripcion, descripcionLeng,
fechaRecepcion, mrr, nivel1, nivel2, nivel3, codigoInvente`.

`id` de concesión e `idConvocatoria` coinciden con los de `legacy/`.

## Reproducir y actualizar

Solo biblioteca estándar, Python 3.9+. Un único hilo, 1 s entre peticiones (variable
`BDNS_DELAY`), páginas de 10.000, reintentos con espera exponencial ante timeouts,
`ERR_MANTENIMIENTO_BBDD` o 5xx. Es reanudable: se guarda el progreso por día (y por página en los días enormes)
en `data/.work/`. Los temporales (`.part.csv`, `.state.json`) no se versionan;
los días ya cerrados del mes en curso sí se publican ahí hasta que exista el
`AAAA-MM.csv.gz` mensual.

```sh
python3 scripts/fetch_bdns.py --self-test                       # prueba del filtro
python3 scripts/fetch_bdns.py convocatorias
python3 scripts/fetch_bdns.py concesiones --from 2022-01-01     # ~11 h la primera vez
```

Actualización incremental: la API acepta filtrar por **fecha de registro**
(`fechaRegInicio`/`fechaRegFin`) si va acompañada de una ventana `fechaDesde`/`fechaHasta`
(sola, agota el tiempo con `ERR_MANTENIMIENTO_BBDD`). Esto recupera también lo que se
registró tarde con fechas de concesión antiguas:

```sh
python3 scripts/fetch_bdns.py incremental --from 2026-11-25
```

Escribe `data/incremental/AAAA-MM-DD.csv.gz` (una fila por concesión registrada ese día).
Quien consuma el volcado debe hacer *upsert* por `id`.

Buenas prácticas del SNPSAP: [guía de la API](https://www.infosubvenciones.es/bdnstrans/estaticos/ayuda/Buenas%20pr%C3%A1cticas%20API%20SNPSAP.pdf)
(límite de 10 GET/s por IP, sin concurrencia).

## Estado

Ver `data/manifest.json` (generado el 6 de diciembre de 2026). El volcado inicial
está publicado: concesiones a personas jurídicas de enero de 2022 a noviembre de
2026 en `data/concesiones/`, y los días 1–6 de diciembre de 2026 (mes aún abierto)
en `data/.work/`. Convocatorias desde 2008 hasta 2026 en `data/convocatorias/`.
