@echo off
cd /d "%~dp0sistema"
rem sem nuvem: a IA fica desligada e a ficha sai das regras de texto
rem para ligar a leitura pela IA (Gemini no Google Cloud, com o gcloud deste computador logado):
rem set ROBO_PROJETO=autus-ia-tjmt
python app_web.py
pause
