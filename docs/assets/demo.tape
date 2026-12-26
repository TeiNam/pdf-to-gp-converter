# README 데모의 터미널 장면. morning-arpeggio.pdf(직접 만든 합성 악보)가 있는 폴더에서 `vhs docs/assets/demo.tape`
Output term.gif
Set Width 1160
Set Height 420
Set FontSize 21
Set FontFamily "MesloLGLDZ Nerd Font Mono"
Set Padding 28
Set Theme "Catppuccin Mocha"
Set TypingSpeed 40ms
Set Shell bash
Hide
Type `rm -rf gp && export PS1='\[\e[1;32m\]$\[\e[0m\] ' && clear` Enter
Sleep 500ms
Show
Sleep 400ms
Type `uv run convert.py morning-arpeggio.pdf --tempo 92 --title "Morning Arpeggio"` Enter
Sleep 3s
Type "open gp/morning-arpeggio.gp5"
Sleep 900ms
