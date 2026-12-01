# Сборка и разработка

Для сборки wheel нужен Python 3.12 или новее. Для сборки Orca в Windows x64 нужны Visual Studio с инструментами C++, Git, CMake и Perl. Разместите рабочий каталог по короткому пути, чтобы компилятор мог открыть заголовки OpenCascade. Параметры штатного скрипта описаны в [build_win.bat для OrcaSlicer v2.5.3](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/build_win.bat).

## Собрать wheel

Выполните команду из корня репозитория в PowerShell.

```powershell
python -B .\tools\build_wheel.py --output-dir .\dist
```

Результат — `dist/cura_style_raft_prototype-0.1.0a7-py3-none-any.whl`. Wheel загружается в Orca с патчем из этого репозитория.

## Собрать Orca с патчем

Из корня этого репозитория получите исходники и проверьте базовый коммит.

```powershell
$root = (Get-Location).Path
$orca = Join-Path $root 'work/orca-2.5.3'
$patch = Join-Path $root 'patches/orca-raft-api.patch'
New-Item -ItemType Directory -Path (Join-Path $root 'work') -Force | Out-Null
git clone --depth 1 --branch v2.5.3 https://github.com/OrcaSlicer/OrcaSlicer.git $orca
if ($LASTEXITCODE -ne 0) { throw 'Не удалось получить исходники OrcaSlicer' }
if ((git -C $orca rev-parse HEAD) -ne '40c05129f566f3aef354ef4f9a6b3761fc678365') {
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

Штатный скрипт складывает приложение в `build/OrcaSlicer` внутри исходников Orca. Для переносимого комплекта поместите туда wheel, `Start Cura Raft.cmd`, `prepare_profiles.py` и `CuraRaft-install-state.json`. Рядом с `orca-slicer.exe` должна быть папка `CuraEngine-5.13.0` с движком и его DLL. Возьмите её из готового комплекта или проверьте свои файлы по [манифесту CuraEngine](CURA_BINARY_PROVENANCE.json).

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
