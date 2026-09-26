import os

def create_startup_vbs():
    startup_dir = os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup")
    vbs_path = os.path.join(startup_dir, "train_tracker.vbs")
    
    main_py_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    
    # Properly escaped VBScript string using safe concatenation
    vbs_content = (
        "' Wait 30 seconds for Wi-Fi to connect\n"
        "WScript.Sleep 30000\n\n"
        "' Launch Python script silently\n"
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.Run "pythonw.exe ""{main_py_path}""", 0, False\n'
    )
    
    with open(vbs_path, "w") as f:
        f.write(vbs_content)
        
    print(f"Successfully created startup script at: {vbs_path}")
    print("The tracker will now automatically start 30 seconds after you log in.")
    print("You can start it right now by simply running 'pythonw main.py'.")

if __name__ == "__main__":
    create_startup_vbs()
