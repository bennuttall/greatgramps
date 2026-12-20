======
Docker
======

greatgramps needs to import the ``gramps`` Python package, which can be difficult to arrange outside
of Linux. On a Mac, for example, Gramps is an application bundle with its own copy of Python. The
Docker image avoids this by including its own copy of Gramps, so all it needs from your computer is
your Gramps database.

Setup
=====

Install `Docker <https://docs.docker.com/get-started/get-docker/>`_, then clone the repository:

.. code-block:: bash

    git clone https://github.com/bennuttall/greatgramps
    cd greatgramps

Create a ``.env`` file in this directory with the full path of your ``grampsdb`` directory (see
:doc:`../overview/index` for where to find it). On a Mac:

.. code-block:: bash

    GRAMPSDB=${HOME}/Library/Application Support/gramps/grampsdb

Use ``${HOME}`` rather than ``~``, which is not expanded here.

``GRAMPSDB`` can also be the directory of a single tree, the one containing ``sqlite.db``. Either
way, it is available at the same path inside the container, so ``config.yml`` can use the same
paths as on your computer.

Gramps version
--------------

The image must have the same version of Gramps as the one you use, as each version has its own
database format. The default is Gramps 6.0. If you use Gramps 5.1, add this to ``.env``:

.. code-block:: bash

    DEBIAN_RELEASE=bookworm

If the build fails with ``ValueError: not enough values to unpack``, the versions don't match.

Language
--------

Gramps translates names such as place types, and sorts, according to your locale. This is taken from
the ``LANG`` environment variable. To use a different one, set it in your shell when running a
command, e.g. ``LANG=en_GB.UTF-8 docker compose run --rm grgr build``.

Usage
=====

Any ``grgr`` command can be run with ``docker compose run --rm grgr``. The image is built the first
time you run it. Create a ``config.yml``, then build the site:

.. code-block:: bash

    docker compose run --rm grgr config
    docker compose run --rm grgr build

The site is written to ``www``. If you change ``output_dir``, use a relative path, as only this
directory is shared with the container.

After updating greatgramps with ``git pull``, rebuild the image with ``docker compose build``.

Your database is mounted read-only, so commands which modify it, such as ``grgr add-person``, can't
be used in Docker.

Media
-----

Gramps finds media with relative paths in the tree's base media path, which is set in Gramps's
Preferences as the **Base path for relative media paths**. If your media is in the tree's directory,
set this to ``.``, so it works wherever the tree is, including in Docker and on other computers. If
a file isn't found there, greatgramps looks in the tree's directory instead, and warns.

Media outside the tree's directory
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Only the ``grampsdb`` directory is shared with the container. If your media files are elsewhere,
share that directory too, at the same path, by creating a ``compose.override.yaml``:

.. code-block:: yaml

    services:
      grgr:
        volumes:
          - /Users/me/Pictures/Family:/Users/me/Pictures/Family:ro

File ownership on Linux
-----------------------

The site is written as user and group ID 1000. If yours are different (check with ``id``), set them
in ``.env``:

.. code-block:: bash

    DOCKER_UID=1001
    DOCKER_GID=1001
