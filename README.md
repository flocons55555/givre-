# Givre

Nettoyeur de disque gratuit et libre pour Windows 10 et 11. Il trouve les caches inutiles, les dossiers en double et les dossiers les plus lourds. Vous choisissez ce qui part.

![Givre, onglet Doublons, avec des données de démonstration](docs/doublons.jpg)

*Free, open source disk cleaner for Windows: caches, identical folders, largest folders. French interface.*

## Ce que fait Givre

- **Caches** : fichiers temporaires de plus de 24 heures, caches de navigateurs, de Discord, de VS Code, de npm, de pip, shaders, rapports de plantage, corbeille.
- **Doublons** : dossiers dont tous les fichiers ont le même nom et le même contenu, vérifiés par une empreinte du fichier entier.
- **Dossiers** : tous vos disques internes, du dossier le plus lourd au plus léger.

Givre n'envoie rien sur Internet et ne demande pas les droits administrateur.

## Protections

- Windows, Program Files, ProgramData, AppData, les autres comptes et les jeux Steam ou Xbox sont verrouillés. Seuls les caches listés plus haut sont nettoyés dans AppData.
- Avant d'effacer un doublon, Givre relit les deux dossiers. La dernière copie est toujours gardée.
- Les liens et les jonctions ne sont jamais suivis.
- Les sous-dossiers d'un projet de code ou d'un programme ne sont pas proposés comme doublons.
- Les dossiers vont à la corbeille par défaut. Les caches sont effacés définitivement.

Givre ne sait pas si un dossier personnel vous est utile. Vérifiez la sélection, et gardez une sauvegarde de ce qui compte.

## Installer

Téléchargez `Givre-windows.zip` dans l'onglet Releases, décompressez-le, puis lancez `Givre.exe`. Le programme n'est pas signé : Windows SmartScreen peut afficher un avertissement.

## Lancer depuis le code

Il faut Python 3.12 ou plus récent et WebView2, déjà présent sur Windows 11.

```powershell
pip install -r requirements-dev.txt
python -m givre       # lancer
python -m pytest      # tester
./build.ps1           # créer dist\Givre\Givre.exe
```

Pour travailler l'interface sans toucher au disque, servez `givre/ui` avec `python -m http.server` et ouvrez `index.html?demo`.

## Licence

[MIT](LICENSE)
