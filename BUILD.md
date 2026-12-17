# Сборка и разработка

Для сборки wheel нужен Python 3.12 или новее. Для сборки Orca в Windows x64 нужны Visual Studio с инструментами C++, Git, CMake и Perl. Разместите рабочий каталог по короткому пути, чтобы компилятор мог открыть заголовки OpenCascade. Параметры штатного скрипта описаны в [build_win.bat для OrcaSlicer v2.5.4](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.4/build_win.bat).

## Собрать wheel

Выполните команду из корня репозитория в PowerShell.

```powershell
python -B .\tools\build_wheel.py --output-dir .\dist
```

Результат — `dist/cura_style_raft_prototype-0.1.0a10-py3-none-any.whl`. Wheel загружается в Orca с патчем из этого репозитория.

## Упаковать следующий Windows-релиз из готовых бинарников

Используйте [`tools/Repack-Windows.py`](tools/Repack-Windows.py), если версии и код OrcaSlicer и CuraEngine остались прежними, а обновились, например, Python-плагин, загрузчик или документация. Скрипту нужны Python 3.12 или новее, Git и официальный Windows x64 ZIP предыдущего выпуска с `WINDOWS_BINARY_PROVENANCE.json` внутри. Первый подходящий выпуск — [`v0.1.0a8`](https://github.com/Yawllen/cura-style-raft/releases/tag/v0.1.0a8).

1. Скачайте Windows x64 ZIP и `SHA256SUMS.txt` из одного выпуска. Если его тега нет в локальном репозитории, получите его командой `git fetch origin tag v0.1.0a8`, подставив нужный тег.
2. В рабочей копии нового релиза обновите версию в `tools/build_wheel.py`, метаданных `cura_raft_plugin.py` и `CuraRaft-install-state.json`. В `Start Cura Raft.cmd` укажите новый wheel и каталог профиля. Обновите `README.md`, `PLUGIN_INSTALL.md` и `NOTICE.md` под новый выпуск.
3. Из корня рабочей копии выполните в PowerShell. В примере исходный выпуск — `a8`, следующий — `a9`.

   ```powershell
   $previous = 'G:\Releases\cura-style-raft\a8'
   $output = 'G:\Releases\cura-style-raft\a9'
   python -B .\tools\Repack-Windows.py --repo . `
     --seed (Join-Path $previous 'OrcaSlicer-CuraRaft-2.5.3-0.1.0a8-Windows-x64.zip') `
     --checksums (Join-Path $previous 'SHA256SUMS.txt') `
     --out $output
   ```

Скрипт сверяет SHA-256 исходного ZIP, коммиты из `VERSIONS.json` и патчи. Для патча OrcaSlicer он допускает изменения в `tests/`. При изменении базового коммита, патча CuraEngine или части патча OrcaSlicer за пределами `tests/` соберите соответствующий компонент заново по разделам ниже. Пересборка также нужна, если для выпуска требуется изменить зависимости, параметры нативной сборки или другие файлы приложения, унаследованные из исходного ZIP.

В новом или пустом каталоге `--out` появятся Windows ZIP, отдельный wheel, `WINDOWS_BINARY_PROVENANCE.json` и `WINDOWS-SHA256SUMS.txt` с хешами ZIP и wheel. Добавьте сгенерированный манифест в исходники нового выпуска. Подготовьте архивы исходников и общий `SHA256SUMS.txt` со всеми файлами релиза отдельно.

Перед публикацией распакуйте новый ZIP и запустите `Start Cura Raft.cmd`. Проверьте, что команда `.\CuraEngine-5.13.0\CuraEngine.exe help` из распакованного каталога выводит `Cura_RaftPlan version 1`. Нарежьте модель с плагином и убедитесь, что рафт появился в предпросмотре как **Support** и вошёл в экспортированный G-code.

## Собрать Orca с патчем

Из корня этого репозитория получите исходники и проверьте базовый коммит. Используйте отдельный короткий путь для Orca. При длинном пути MSVC может не открыть заголовки зависимостей, даже если Git успешно получил их.

```powershell
$root = (Get-Location).Path
$orca = 'C:\orca-src\orca-2.5.4'
$patch = Join-Path $root 'patches/orca-raft-api.patch'
New-Item -ItemType Directory -Path (Split-Path -Parent $orca) -Force | Out-Null
git -c core.longpaths=true clone --depth 1 --branch v2.5.4 https://github.com/OrcaSlicer/OrcaSlicer.git $orca
if ($LASTEXITCODE -ne 0) { throw 'Не удалось получить исходники OrcaSlicer' }
if ((git -C $orca rev-parse HEAD) -ne '74449c731fb5ebcbb13dd950aa2016feef83a76c') {
    throw 'Неожиданный коммит OrcaSlicer'
}
git -C $orca apply --check $patch
if ($LASTEXITCODE -ne 0) { throw 'Патч не подходит к исходникам' }
git -C $orca apply $patch
if ($LASTEXITCODE -ne 0) { throw 'Не удалось применить патч' }
```

Соберите зависимости и приложение в режиме Release.

```powershell
Push-Location $orca
try {
    .\build_win.bat -ds -i --arch x64
    if ($LASTEXITCODE -ne 0) { throw 'Сборка OrcaSlicer завершилась ошибкой' }
} finally {
    Pop-Location
}
```

Штатный скрипт складывает приложение в `build/OrcaSlicer` внутри исходников Orca. Для переносимого комплекта поместите туда wheel, `Start Cura Raft.cmd`, `prepare_profiles.py` и `CuraRaft-install-state.json`. Рядом с `orca-slicer.exe` разместите папку `CuraEngine-5.13.0` с движком, собранным с патчем, и его DLL. Перед упаковкой проверьте движок по инструкции ниже.

## Подготовить CuraEngine с режимом расчёта рафта

Патч [cura-raft-plan.patch](patches/cura-raft-plan.patch) рассчитан на CuraEngine `5.13.0` из коммита `636f9608621fd1d6c1b75ad2a969de53beabfbc6`. Получите этот тег в отдельный рабочий каталог, сверьте SHA, проверьте патч командой `git apply --check` и примените его.

Соберите CLI движка в режиме Release по инструкции UltiMaker. Для запуска из плагина достаточно сборки с отключёнными поддержкой Arcus и плагинами CuraEngine. Укажите путь к полученному `CuraEngine.exe` в параметрах плагина или поместите его вместе с зависимыми DLL в локальную копию переносимого комплекта.

`Start Cura Raft.cmd` задаёт путь к движку по умолчанию — `CuraEngine-5.13.0\CuraEngine.exe` рядом с `orca-slicer.exe`. Перед упаковкой проверьте этот файл из каталога комплекта в PowerShell.

```powershell
& '.\CuraEngine-5.13.0\CuraEngine.exe' help
```

Убедитесь, что в выводе есть строка `Cura_RaftPlan version 1`.

Если в настройках плагина сохранён путь к штатному `CuraEngine.exe`, очистите поле `CuraEngine 5.13.0` в `Process > Others > Plugin Configuration` и сохраните настройки. Указанный вручную путь имеет приоритет. Для проверки нового выпуска используйте его профиль. `Start Cura Raft.cmd` сохраняет ранее установленный wheel в профиле с тем же номером версии.

Манифест [CURA_BINARY_PROVENANCE.json](CURA_BINARY_PROVENANCE.json) содержит хеши официальной сборки CuraEngine. С ней плагин работает в режиме совместимости и запускает полную нарезку Cura. [Сборка CuraEngine из исходников](https://github.com/Ultimaker/CuraEngine/wiki/Building-CuraEngine-From-Source)

## Запустить Python-генератор отдельно

Укажите путь к CuraEngine 5.13.0. Команда создаёт JSON-план на синтетическом профиле из `examples/machine.json`.

```powershell
New-Item -ItemType Directory -Path .\work -Force | Out-Null
python -B -m cura_style_raft --engine 'C:\path\to\CuraEngine.exe' --definition resources/fdmprinter.def.json --machine examples/machine.json --work-dir work --output work/raft.plan.json examples/rectangle.stl
```

Для печати используйте G-code, экспортированный OrcaSlicer. Промежуточный G-code и планы из `examples/` предназначены для сравнения траекторий.

## Адресные проверки

```powershell
python -B -m unittest discover -s tests -p test_backend.py
python -B -m unittest discover -s tests -p test_orca_plugin.py
```

Для проверки с реальным CuraEngine задайте `CURA_RAFT_INTEGRATION=1`, `CURA_RAFT_ENGINE` и `CURA_RAFT_DEFINITION`, затем запустите `python -B -m unittest discover -s tests -p test_integration.py`. Подтверждённые результаты готовой сборки приведены в [COMPARISON.md](COMPARISON.md).

Для проверки ускоренного режима дополнительно задайте `CURA_RAFT_PLAN_INTEGRATION=1` и укажите в `CURA_RAFT_ENGINE` собранный движок с патчем. Тест сравнивает расписание, координаты, экструзию и скорость полного и сокращённого режимов. Один сценарий добавляет STL основания поддержек.
