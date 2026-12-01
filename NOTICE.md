# Лицензии и происхождение

Новый код прототипа предоставляется под AGPL-3.0-or-later. Текст лицензии находится в `licenses/AGPL-3.0.txt`.

- Изменения OrcaSlicer основаны на `v2.5.3`, коммит `40c05129f566f3aef354ef4f9a6b3761fc678365`. Уведомления и лицензия AGPLv3 сохранены.
- CuraEngine 5.13.0 запускается отдельным процессом. Для выпуска a8 его собрали из коммита `636f9608621fd1d6c1b75ad2a969de53beabfbc6` с [патчем нативного рафта](patches/cura-raft-plan.patch). Лицензия движка — AGPLv3-or-later. Бинарник и DLL поставляются в Windows ZIP отдельно от wheel.
- `resources/fdmprinter.def.json` и `resources/fdmextruder.def.json` скопированы без содержательных изменений из Cura commit `1fb8a7610460e03ec62da950d1c173a249b23b59`. Upstream Cura LICENSE содержит LGPLv3, его копия — `licenses/Cura-LGPL-3.0.txt`. Формулы настроек и названия принадлежат соответствующему upstream.

В переносимом комплекте движок расположен в `CuraEngine-5.13.0`. В этой папке лежат лицензии движка и его зависимостей. Хеши бинарников выпуска находятся в `WINDOWS_BINARY_PROVENANCE.json` в ZIP и в репозитории.

DLL OpenCascade для a8 собраны из OCCT V8_0_1 штатной сборкой зависимостей OrcaSlicer 2.5.3. Копии лицензии LGPL 2.1 и исключения OpenCascade входят в Windows ZIP. Манифесты `CURA_BINARY_PROVENANCE.json` и `OPEN_CASCADE_PROVENANCE.json` относятся к исходным официальным бинарникам, использованным в предыдущих сборках.

Комплект включает FFmpeg из сборки, указанной в рецепте OrcaSlicer `deps/FFmpeg/FFMPEG.cmake`. В ZIP приложена лицензия из этой сборки. [Скрипты сборки и бинарный выпуск](https://github.com/Noisyfox/FFmpeg-Builds-Orca/releases/tag/autobuild-2026-09-18-16-50), [ревизия исходников FFmpeg](https://github.com/FFmpeg/FFmpeg/tree/887d4b49194fce2772c9bd8ea1cd4cba679ad905).

Исходники upstream доступны по ссылкам в `ARCHITECTURE.md`. Для сборки изменённой Orca нужен полный checkout и его штатные зависимости.
