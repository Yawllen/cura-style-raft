# Лицензии и происхождение

Новый код прототипа предоставляется под AGPL-3.0-or-later. Текст лицензии находится в `licenses/AGPL-3.0.txt`.

- Изменения OrcaSlicer основаны на `v2.5.4`, коммит `74449c731fb5ebcbb13dd950aa2016feef83a76c`. Уведомления и лицензия AGPLv3 сохранены.
- CuraEngine 5.13.0 запускается отдельным процессом. Его исходники не копируются в Python-генератор. Upstream лицензирован под AGPLv3-or-later; бинарник и DLL в автономный wheel не включаются. В выпуск a10 входит сборка CuraEngine из a9 с патчем `patches/cura-raft-plan.patch`.
- `resources/fdmprinter.def.json` и `resources/fdmextruder.def.json` скопированы без содержательных изменений из Cura commit `1fb8a7610460e03ec62da950d1c173a249b23b59`. Upstream Cura LICENSE содержит LGPLv3, его копия — `licenses/Cura-LGPL-3.0.txt`. Формулы настроек и названия принадлежат соответствующему upstream.

В переносимом комплекте движок расположен отдельно в `CuraEngine-5.13.0`. В этой папке лежат лицензия движка и лицензии зависимостей. Хеши бинарников указывает `WINDOWS_BINARY_PROVENANCE.json`.

DLL OpenCascade 8.0.1 входят в комплект зависимостей Windows x64. Их происхождение и хеши указывает `WINDOWS_BINARY_PROVENANCE.json`.

Исходники upstream доступны по ссылкам в `ARCHITECTURE.md`. Для сборки изменённой Orca нужен полный checkout и его штатные зависимости.
