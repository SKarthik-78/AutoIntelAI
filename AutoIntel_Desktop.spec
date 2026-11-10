# Build:  pyinstaller AutoIntel_Desktop.spec
# Output: dist/AutoIntelAI.exe
a = Analysis(
    ["frontend/pyside_dashboard.py"],
    pathex=["."],
    datas=[("assets", "assets")],
    hiddenimports=["backend.main", "backend.models", "backend.database"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
          name="AutoIntelAI", console=False, upx=False)
