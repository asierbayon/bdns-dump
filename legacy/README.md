# Volcado histórico (2018 – 24/03/2022)

Copia literal, byte a byte, de los tres ficheros de
[JaimeObregon/subvenciones](https://github.com/JaimeObregon/subvenciones/tree/main/files)
(repositorio archivado; licencia GPL-3.0). Es la **única copia pública** de las
concesiones de 2018 a 2021: la API oficial solo sirve desde el 1 de enero de 2022.

| Fichero | Tamaño | SHA-256 |
| --- | --- | --- |
| `convocatorias.csv.gz` | 22.529.730 B | `314c0d5475b51cf50fd5557561c21e7a5780fa754a83dd9c50a5cad559cf825c` |
| `juridicas_1.csv.gz` | 77.503.376 B | `e2c87731f54762f445d5a45107821fdd7379b0b70c4903b571543b26404ef28d` |
| `juridicas_2.csv.gz` | 75.020.650 B | `6d39712f0a13b8f162f0aaf1bf0da7b278170b3f6f579ed74b1d4e76f4161d35` |

CSV con gzip, **sin cabecera**, UTF-8. Solo personas jurídicas. Columnas (por posición):

- `convocatorias`: `id, codigo_bdns, MRR, administracion, departamento, organo, fecha_registro (dd/mm/aaaa), titulo, url_bases, titulo_cooficial` y tres columnas sin significado conocido.
- `juridicas`: `id, id_convocatoria, administracion, departamento, organo, titulo_convocatoria, url_bases, apli_presupuestaria, fecha_concesion (dd/mm/aaaa), beneficiario ("NIF NOMBRE"), importe, instrumento, ayuda_equivalente, detalles, codigo_bdns, valor_desconocido, id_interna`.

Los `id` de concesión y de convocatoria coinciden con `id` e `idConvocatoria` de la
API actual, así que `legacy/` y `data/` se pueden unir y deduplicar por `id`.
