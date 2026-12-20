=======
Windows
=======

greatgramps needs to import the ``gramps`` Python package, which the Windows version of Gramps
doesn't provide. The easiest way to run greatgramps on Windows is in `WSL
<https://learn.microsoft.com/windows/wsl/>`_ (Windows Subsystem for Linux), which runs Linux
alongside Windows. Gramps and greatgramps are then installed as on Linux, with no need for Docker.

Setup
=====

Gramps in WSL must be the same version as the one you use on Windows, as each version has its own
database format. The current Windows version of Gramps is 6.0, which is in Debian 13 or later, so
install the Debian distribution of WSL. In PowerShell:

.. code-block:: powershell

    wsl --install -d Debian

Then in Debian, check that ``cat /etc/debian_version`` shows 13 or later, and install Gramps and
greatgramps:

.. code-block:: bash

    sudo apt install gramps python3-icu python3-venv ghostscript locales
    python3 -m venv --system-site-packages ~/greatgramps
    ~/greatgramps/bin/pip install "greatgramps[cli,html,pdf]"

If you use Gramps 5.1 on Windows, install Ubuntu 24.04 instead, which has Gramps 5.1, with
``wsl --install -d Ubuntu-24.04``.

Language
--------

WSL starts without a locale for your language, so Gramps uses American English for names such as
place types. To use British English, for example:

.. code-block:: bash

    sudo sed -i 's/^# en_GB.UTF-8/en_GB.UTF-8/' /etc/locale.gen
    sudo locale-gen
    echo 'export LANG=en_GB.UTF-8' >> ~/.bashrc

On Ubuntu, use ``sudo locale-gen en_GB.UTF-8`` in place of the first two commands.

Your Gramps database
====================

Windows drives are available in WSL under ``/mnt``. Gramps keeps its trees in
``%APPDATA%\gramps\grampsdb``, so in ``config.yml`` use a path like:

.. code-block:: yaml

    db_path: /mnt/c/Users/me/AppData/Roaming/gramps/grampsdb/xxxxxxxx

Then configure and build your site as described in :doc:`../overview/index`.

Reading files from ``/mnt`` is slow, so the first build, which converts all your photos, can take a
long time. Building from a copy of the tree in WSL's own file system, for example a git clone of it,
is much faster.

Media
-----

Media paths relative to the tree's base media path work, including the backslashes Gramps uses on
Windows. If your media is in the tree's directory, set the **Base path for relative media paths** in
Gramps's Preferences to ``.``, so it is found wherever the tree is. Media with absolute Windows
paths, such as ``C:\Pictures\photo.jpg``, can't be found from WSL.
