' Creates a working shortcut (Poehali.lnk) next to this script
Set sh = CreateObject("WScript.Shell")
Set lnk = sh.CreateShortcut("C:\Projects\ScalpScannerAI\scripts\Poehali.lnk")
lnk.TargetPath = "C:\Projects\ScalpScannerAI\scripts\run_screener.bat"
lnk.WorkingDirectory = "C:\Projects\ScalpScannerAI\scripts"
lnk.IconLocation = "C:\Projects\ScalpScannerAI\scripts\poehali.ico,0"
lnk.WindowStyle = 1
lnk.Description = "ScalpScanner"
lnk.Save
