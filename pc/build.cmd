@echo off
rem builds Footage.exe with the compiler that is part of Windows:  build.cmd OUT.exe
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:winexe /platform:x64 /out:"%~1" "%~dp0Footage.cs"
