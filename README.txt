DEFCON on a globe, for Windows 10 and 11
========================================

STARTING

1. Unpack everything: right click on the zip file, "Extract All".  Do not start
   the game from inside the zip file.

2. Start Defcon.exe in the new folder.

   Windows shows "Windows protected your PC", because the program carries no
   signature that Microsoft knows.  Click "More info", then "Run anyway".  It
   asks once.  (Or, before unpacking: right click on the zip file, Properties,
   tick "Unblock".)

   There is no "Run anyway" on PCs with Smart App Control switched on.  Those
   only run programs that are signed or well known.

3. Windows asks whether Defcon may use the network.  Tick "Private networks"
   and allow it.  If your network at home, or WireGuard, counts as a public one
   for Windows, tick "Public networks" as well.

   Did you click Cancel?  Windows Security, Firewall & network protection, "Allow
   an app through firewall", and tick Defcon there.


SCREEN

The game starts in full screen on your main monitor and leaves its resolution
alone.  Alt+Enter switches between full screen and a window.  The window can be
resized, maximised and snapped to an edge, and comes back where it was.

Options, Screen has the rest: which monitor, the size of the interface (it
follows the scaling of Windows; choose one yourself if texts are too small or
too large), vertical sync, a frame limit, anti-aliasing.


YOUR FILES

Type these into the address bar of the Explorer:

Preferences        %APPDATA%\Defcon Globe
Logs, crashes      %LOCALAPPDATA%\Defcon Globe
Screenshots        Pictures\Defcon Globe         (key P during a match)

To keep everything in the folder of the game instead, on a USB stick for
example, put an empty file named preferences.txt next to Defcon.exe before you
start it.

If the game crashes, it says so and leaves a file "crash <date>.dmp" in the log
folder.  Nothing is sent anywhere.  That file and debug.txt from the same folder
are what somebody needs to find the reason.


PLAYING TOGETHER

Everybody needs the same zip file.  There is no server in the middle and no
key: one of you opens the game, the others join.

To open a game, click New Game.  The lobby shows your address under "Friends can
join you at".

In the same home       The game shows up under Join Game.
Over the internet      Put everybody into one Tailscale or WireGuard network
                       first.  Then Join Game, type the address of the PC that
                       opened the game (Tailscale shows it, 100.x.y.z, or use
                       its name there) into "Friend's address", Join Address.
Without such a network The one who opens the game forwards UDP port 5010 on the
                       router, and the others join the router's address.

The one who opens the game has to allow it in the firewall, step 3.


PLAYING AGAINST A LANGUAGE MODEL

defcon-headless.exe is the game without a window.  It takes a normal seat in
your match, and a program gives the orders: a language model with your own key,
or a script of yours.  Double-clicking it only opens a black window that waits
for such a program.  The tools are in the folder "ai" and need Python 3.10 or
later from python.org.  Start them from this folder, so that they find
defcon-headless.exe; "ai\README.md" has the commands.

It listens for programs on this PC only.  To join a match it needs the same
permission in the firewall as the game, step 3.


SOUND

Sounds and music were made for this version and are in data\sounds.  The
volumes are under Options, Sound.  Without a sound device the game simply
stays silent.


MAP

Coastlines and borders come from Natural Earth, the cities from the United
Nations, see data\earth\free\README.md.  If you own DEFCON, main.dat from its
folder in this one brings back the original map.  Matches with other people
always use the cities that are in here.


WHEN SOMETHING IS WRONG

Too small or too big                 Options, Screen, Interface Size.
No picture                           Delete preferences.txt (see YOUR FILES), or
                                     set ScreenWindowed = 1 in it.
Stops with an error                  Send us debug.txt, and blackbox.txt or the
                                     crash file if there is one (YOUR FILES).

Nothing is installed.  To get rid of the game, delete the folder, and the three
under YOUR FILES if you like.
