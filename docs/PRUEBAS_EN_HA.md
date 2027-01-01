# Pruebas en un Home Assistant desechable

`app/sim/ha_checks.py` maneja la aplicación a través de un Home Assistant de verdad. **No usarlo con uno real:** crea, corta y desmonta sin preguntar.

Lo que espera encontrar:

- Home Assistant OS en una máquina virtual, en `127.0.0.1:8080`, recién instalado, con las cuentas `duena` (propietaria) y `normal`. La contraseña está en `ha_client.py` y solo sirve ahí.
- La aplicación en `local_apps/music_library_manager`.
- Un servidor Samba con cifrado obligatorio y las carpetas compartidas `pruebas` y `copias`, que la máquina virtual vea en `10.0.2.2`. Es la dirección que QEMU da al equipo anfitrión.
- `MLM_TEST_NAS`: ruta local de `pruebas`. `copias` tiene que estar a su lado. `MLM_TEST_VM`: programa que ejecuta una orden en la máquina virtual por SSH.

```bash
python3 app/sim/ha_checks.py install access readonly upload publish complete cut edit folders replace copies settings busy convert videos films genres changelog unmounted
```

`update` sustituye a `install` para probar el paso de una versión instalada antes a la actual.

`share` necesita además un Music Assistant que lea la misma carpeta: `MLM_TEST_MA`, con su dirección, y `MLM_TEST_MA_TOKEN`.

La preparación de la máquina virtual es manual y no está automatizada.
