# Что осталось по Cura-style raft

Все три оптимизации и отключение диагностики в режиме плагина внесены в рабочее дерево. CuraEngine собран, сравнения траекторий и 32 адресных Python-теста прошли. В Orca собраны зависимости и `libslic3r` с изменённым `Print.cpp`. Сборка тестовых целей остановлена до завершения.

## Оставшиеся проверки

- [ ] Дособрать `fff_print_tests` и `slic3rutils_tests` в режиме Release. Использовать существующее дерево `C:/crfx-23102/o/build` с собранными зависимостями.
- [ ] Запустить адресные тесты Orca. В `fff_print_tests` проверить срок жизни и очистку каталога одной нарезки. В `slic3rutils_tests` проверить пакетную запись STL, обработку некорректной сетки и преобразования экземпляров модели.
- [ ] Запустить тест `[ExternalRaftPlugin]` в `slic3rutils_tests` с текущим wheel и собранным CuraEngine. Тест должен установить плагин во временный профиль, нарезать модель и проверить рафт в предпросмотре и итоговом G-code.

Команда продолжит сборку тестовых целей в сохранённом дереве.

```powershell
cmake --build 'C:/crfx-23102/o/build' --config Release --target fff_print_tests slic3rutils_tests --parallel 4
```

Перед запуском теста wheel задайте пути в окружении тестового процесса.

```powershell
$env:CURA_RAFT_WHEEL = 'C:/Users/Yawllen/AppData/Local/Temp/codex-scratch/cura-style-raft/full-raft-01a23102/wheel/cura_style_raft_prototype-0.1.0a7-py3-none-any.whl'
$env:CURA_RAFT_ENGINE = 'C:/Users/Yawllen/AppData/Local/Temp/codex-scratch/cura-style-raft/full-raft-01a23102/engine-work/src/build/Release/CuraEngine.exe'
$env:ORCA_CURA_RAFT_ENGINE = $env:CURA_RAFT_ENGINE
```

Журнал остановленной сборки находится в `C:/crfx-23102/fff-build-ca.stdout.log`. Общие команды и требования к окружению описаны в [BUILD.md](BUILD.md).
