<!-- Fichier réalisé avec une assistance IA. -->

# Feuille de route de DebLauncher

Évolutions prévues, pas encore commencées. Ces éléments sont hors périmètre de la v1.

## Logiciels livrés en plusieurs `.deb`

Aujourd'hui, DebLauncher installe un seul `.deb` à la fois. Certains logiciels sont livrés en plusieurs paquets, par exemple LibreOffice officiel (un `.deb` par module : Writer, Calc, Impress…). Ils ne peuvent donc pas être installés en une fois.

Piste : accepter plusieurs `.deb` d'un même logiciel dans une seule opération, avec une simulation APT commune, une seule confirmation et un seul conteneur.

## Actions du clic droit dans le menu

Les actions du clic droit fournies par un paquet (par exemple « Nouvelle fenêtre ») sont retirées des entrées de menu, car leur commande se lançait sur l'hôte, où le programme n'existe pas.

Piste : envelopper la commande de chaque action par `deblauncher-run`, comme la commande principale, et mettre aussi à jour ces actions lors de la réparation du lanceur.

## Bouton « Lancer » dans DebLauncher

En v1, une application se lance seulement depuis son entrée dans le menu du bureau. L'entrée `.desktop` contient le conteneur et la commande : le lancement ne dépend pas de l'état local. DebLauncher n'a donc pas de bouton « Lancer ».

Piste : ajouter un bouton « Lancer » sur chaque application dans la fenêtre. Il devra passer par `deblauncher-run`, comme l'entrée du menu, pour garder le démarrage du conteneur, le verrou, les références de lancement, la minuterie d'arrêt et les notifications d'erreur. Il devra aussi être désactivé pendant une opération, et utilisable seulement si l'entrée de menu existe.

## Icônes des applications dans DebLauncher

En v1, la liste des applications affiche une icône générique pour chaque application en bon état et une icône d'avertissement pour une application « à réparer ». L'icône propre à l'application est copiée dans le dossier de données du Flatpak et sert seulement à l'entrée du menu du bureau.

Piste : afficher l'icône de l'application dans sa ligne, à partir du premier fichier de `icon_paths`, avec l'icône générique si le fichier est absent ou illisible. Garder l'icône d'avertissement pour l'état « à réparer », à côté de l'icône de l'application. Actualiser la ligne après une installation, une mise à jour ou une réparation.

## Sauvegarde avant modification

En v1, les diagrammes ne prévoient pas de sauvegarde des données des applications avant une mise à jour ou une désinstallation. Seule la copie `.bak` de l'état local est prévue.

Il faudra définir plus tard s'il faut sauvegarder les dossiers de données confirmés avant une opération, où les stocker, et comment les restaurer.

## Affichage complet des données

L'interface garde une vue digeste et masque par défaut les éléments peu utiles.

Une option permettra de tout afficher de force, par exemple les détails techniques et les chemins masqués.

## Dépendances restantes après désinstallation

Une dépendance peut rester installée après la désinstallation d'une application : elle sert encore à une autre application, elle a été marquée manuelle, ou l'opération a été interrompue avant `autoremove`.

En v1, DebLauncher ne supprime que les dépendances devenues inutiles et ne touche pas au reste.

Le plan affiché avant une désinstallation vient de `apt-get --simulate remove --purge --auto-remove <paquet>`. Il liste tous les paquets devenus inutiles dans le conteneur, y compris ceux restés après une opération interrompue. La désinstallation réelle retire exactement ces paquets. Un paquet devenu inutile à cause d'une autre application est aussi affiché comme « Dépendance ».

Piste future : afficher les paquets orphelins ou marqués manuellement dans un conteneur, expliquer pourquoi ils restent, et proposer un nettoyage contrôlé avec accord de l'utilisateur.

## Mise à jour automatique des applications

En v1, l'utilisateur fournit un nouveau fichier `.deb`. DebLauncher compare le nom du paquet et la version, puis propose la mise à jour s'il est plus récent.

La mise à jour automatique pourrait vérifier plus tard des sources définies par l'utilisateur.

## Indicateurs de confiance d'un `.deb`

Un conteneur Distrobox partage le dossier personnel : un paquet malveillant peut lire et modifier les fichiers de l'utilisateur. La v1 demande donc l'accord avant d'installer. Cette piste vise à aider l'utilisateur à décider.

Avant l'accord, afficher des signaux calculés à partir du paquet, puis éventuellement un score qui les résume.

Signaux simples, lisibles dans le `.deb` :

- scripts `preinst`, `postinst`, `prerm` ou `postrm` présents, avec leur contenu consultable ;
- ajout d'un dépôt APT ou d'une clé de signature (fichiers sous `/etc/apt/sources.list.d` ou `/etc/apt/trusted.gpg.d`), car les mises à jour viendraient ensuite d'une source inconnue ;
- services systemd, tâches planifiées ou fichiers de démarrage automatique ;
- binaires `setuid` ou `setgid` ;
- fichiers installés hors de `/usr` et de `/opt` ;
- origine des dépendances : dépôts Debian officiels ou autre source ;
- nombre de dépendances ajoutées et taille totale ;
- paquet non signé, ou signature invalide.

Signaux croisés avec des sources externes :

- vulnérabilités connues des dépendances, avec le suivi de sécurité de Debian ;
- analyse antivirus optionnelle, par exemple ClamAV ;
- ancienneté et réputation de l'éditeur, quand l'information existe.

Présentation :

- un score simple, par exemple de A à E, toujours accompagné du détail des signaux ;
- jamais présenté comme une garantie. Un paquet bien noté peut être dangereux, un paquet mal noté peut être légitime.

## Bibliothèques manquantes après installation

Après installation, lancer `ldd` sur les binaires des entrées de menu. Si des bibliothèques manquent, prévenir et proposer d'installer les paquets qui les fournissent (`apt-file` ou index Contents).

## Isolation du dossier personnel

Option pour créer un conteneur avec un dossier personnel séparé (`distrobox create --home`). Elle limite ce qu'une application peut lire, mais elle empêche le partage de fichiers avec l'hôte. À réserver aux paquets peu fiables.

## Accès aux GPU dans les conteneurs

En v1, DebLauncher crée les conteneurs avec `distrobox create`, sans option GPU. Distrobox partage déjà `/dev` de l'hôte : avec un GPU Intel ou AMD, `/dev/dri` est visible dans le conteneur, et l'accélération dépend surtout des pilotes Mesa (OpenGL et Vulkan) installés dans le conteneur. Avec un GPU Nvidia, le conteneur doit être créé avec l'option `--nvidia` de Distrobox, sinon l'application tourne sans accélération matérielle.

Piste : détecter le GPU de l'hôte (pilote et périphériques présents, par exemple `/dev/dri` pour Intel et AMD, ou pilote Nvidia), puis activer l'accès dans le conteneur quand c'est nécessaire et possible.

- Nécessaire : l'application demande un GPU, par exemple par un signal dans le `.deb` ou par le choix de l'utilisateur.
- Possible : le noyau de l'hôte, le pilote et les périphériques sont accessibles.

Activation à l'étude : option `--nvidia` de Distrobox pour Nvidia, ou options supplémentaires (`--additional-flags`) pour passer les périphériques et les groupes nécessaires.

Points à vérifier :

- l'option `--nvidia` partage les bibliothèques du pilote Nvidia de l'hôte : il faut le signaler dans la confirmation de création du conteneur ;
- la version du pilote de l'hôte et celle du pilote dans le conteneur doivent rester compatibles ;
- Nvidia : une application qui n'a pas besoin du GPU doit rester dans un conteneur créé sans `--nvidia` ;
- Intel et AMD : vérifier que les pilotes Mesa (OpenGL et Vulkan) sont présents dans le conteneur, et les installer avec l'accord de l'utilisateur s'ils manquent.

## Réparation guidée

- Bouton « Réparer » sur une application marquée « à réparer » : démarrer le conteneur, vérifier le paquet, régénérer le lanceur et l'icône depuis les fichiers du paquet.
- Aujourd'hui, la réparation se limite à régénérer un lanceur dont le chemin a changé, ou à réinstaller avec un `.deb`.

## Reprise d'un état perdu ou inconnu

La v1 couvre le cas principal. Si l'état local est perdu, les conteneurs portant l'étiquette DebLauncher sont retrouvés par inspection. Les applications qui ont une entrée de menu sont reconstruites depuis leurs `.desktop`, avec le statut « à réparer ». L'utilisateur choisit d'adopter, de supprimer ou d'ignorer chaque conteneur.

Reste hors v1 :

- Retrouver les paquets sans entrée de menu dans un conteneur adopté.
- Adopter un conteneur sans étiquette (créé à la main), avec accord explicite.
- Relire la version réellement installée au premier démarrage d'un conteneur adopté, pour lever le statut « à réparer » sans réinstaller.
- Lister les `.desktop` marqués DebLauncher dont le conteneur n'existe plus, avec le choix de les nettoyer.

## Nettoyage après une désinstallation directe du Flatpak

- Outil ou commande qui supprime les conteneurs étiquetés DebLauncher restés dans Podman quand le Flatpak a été désinstallé sans passer par « Supprimer DebLauncher ».

## Paquets sans entrée de menu

- Permettre d'ouvrir un terminal dans le conteneur du paquet, pour les outils en ligne de commande.

## Barres de chargement

- Retravailler les barres de chargement pendant les opérations longues (installation, mise à jour, réparation, démarrage) pour donner une progression plus claire et éviter les blocages de l'interface.

## Limite de conteneurs

- Réglage `max_containers` pour limiter le nombre de conteneurs de secours. Avec l'accord demandé avant chaque création, le risque est déjà borné en v1.

## État et place prise des conteneurs

- Afficher pour chaque conteneur Distrobox son état : allumé, éteint ou en cours d'allumage.
- Afficher la place prise sur le disque par chaque conteneur Distrobox.

## Démarrage d'une application au démarrage du PC

En v1, aucun conteneur ne démarre à l'ouverture de la session : une application se lance depuis son entrée dans le menu.

Piste : permettre de démarrer une application installée automatiquement au démarrage du PC, via `deblauncher-run` pour garder les règles de lancement du menu.
