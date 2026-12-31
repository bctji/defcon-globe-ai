# A dress rehearsal for the table

`python dev/rehearsal/rehearse.py` types the commands of [`ai/docs/TABLE.md`](../../ai/docs/TABLE.md) at a terminal, exactly as they stand there, and plays what follows: thirteen scenes in a minute and a half, without a key,
without the game and without the internet. A wrong key, an empty account, a model whose name is gone, a service that is down before the match or falls silent in the middle of it, two people, a riddle, a file, a match
that a person has opened, a friend who brings his own. `rehearse.py four down` plays these two and shows everything that was to be seen. Run it before anything about the table goes to somebody who will try it with real keys.

What is real: the programs, the addresses of the services, the encryption, the keys that are typed, the language of the game clients. What is not: the services (`world.py`, with the strict stand-ins of
`ai/tests/unit/strict_services.py` and `test_harden_claude.py`), what the models say, and the game (`ai/tests/unit/small_table.py`). At the end each scene looks whether a key has come to the wrong
service or stands in a file. It needs openssl, and Linux or macOS. The names of the services are led here inside the programs only (`names/sitecustomize.py`), nothing on the computer is changed.
