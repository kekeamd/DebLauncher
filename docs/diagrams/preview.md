<!-- Fichier réalisé avec une assistance IA. -->

# Aperçu des diagrammes de DebLauncher

GitHub affiche les diagrammes ci-dessous à partir des sources Mermaid placées dans `current/`.

## Cas d'utilisation

Source : [`current/use-cases.mmd`](current/use-cases.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
flowchart LR
    user(("Utilisateur"))
    fm(("Gestionnaire de fichiers"))
    menu(("Menu des applications"))
    system(("Système"))

    subgraph DL["DebLauncher"]
        uc_install["Installer un fichier .deb"]
        uc_open["Ouvrir un .deb depuis le gestionnaire de fichiers"]
        uc_plan["Voir les paquets concernés et donner son accord"]
        uc_update["Mettre à jour une application avec un .deb plus récent"]
        uc_uninstall["Désinstaller une application"]
        uc_data["Choisir de supprimer ou de conserver les données"]
        uc_list["Voir les applications installées"]
        uc_launch["Lancer une application"]
        uc_stop["Arrêter le conteneur inactif"]
        uc_assoc["Proposer l'association des fichiers .deb"]
        uc_conflict["Utiliser un autre conteneur en cas de conflit, avec accord"]
        uc_rollback["Annuler ou terminer proprement en cas d'échec"]
        uc_check["Vérifier l'état au démarrage"]
        uc_wipe["Supprimer DebLauncher et tout ce qu'il a créé"]
        uc_orphan["Adopter, supprimer ou ignorer un conteneur DebLauncher non suivi"]
        uc_repair["Régénérer un lanceur après un changement de chemin"]
        uc_settings["Modifier la durée d'inactivité ou l'association des fichiers .deb"]
    end

    distrobox[("Distrobox et Podman")]
    apt[("APT dans les conteneurs")]

    user --> uc_install
    user --> uc_update
    user --> uc_uninstall
    user --> uc_list
    user --> uc_assoc
    user --> uc_wipe
    user --> uc_orphan
    user --> uc_repair
    user --> uc_settings
    fm --> uc_open
    menu --> uc_launch
    system --> uc_stop
    system --> uc_check

    uc_open -.->|"inclut"| uc_install
    uc_update -.->|"étend, si le paquet est déjà suivi"| uc_install
    uc_install -.->|"inclut"| uc_plan
    uc_update -.->|"inclut"| uc_plan
    uc_install -.->|"inclut"| uc_conflict
    uc_install -.->|"inclut"| uc_rollback
    uc_check -.->|"inclut"| uc_orphan
    uc_repair -.->|"inclut"| uc_rollback
    uc_update -.->|"inclut"| uc_rollback
    uc_uninstall -.->|"inclut"| uc_rollback
    uc_wipe -.->|"inclut"| uc_rollback
    uc_uninstall -.->|"inclut"| uc_data
    uc_wipe -.->|"inclut"| uc_data

    uc_install --- apt
    uc_update --- apt
    uc_uninstall --- apt
    uc_launch --- distrobox
    uc_stop --- distrobox
    uc_check --- distrobox
    uc_orphan --- distrobox
    uc_wipe --- distrobox
```

## Composants

Source : [`current/components.mmd`](current/components.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Principe : tout ce qui appartient à DebLauncher vit dans le Flatpak ou dans son dossier de données.
flowchart TB
    subgraph FLATPAK["Application Flatpak io.github.kekeamd.DebLauncher"]
        ui["Interface GTK4 et Libadwaita<br/>fichiers Blueprint<br/>boutons désactivés pendant une opération"]
        controller["Contrôleur de l'application<br/>Python"]
        logic["Cœur métier<br/>versions, état, conteneurs, journal d'opération"]
        bridge["Pont vers l'hôte<br/>flatpak-spawn --host<br/>permission org.freedesktop.Flatpak"]
        portal["Portails XDG<br/>sélecteur de fichiers, notifications"]
    end

    subgraph SCRIPTS["Scripts Python 3.9 ou plus du Flatpak exécutés par l'hôte<br/>chemin stable active/files, jamais copiés, supprimés avec le Flatpak"]
        helper["Assistant hôte<br/>deblauncher-host<br/>commandes prévues seulement<br/>arguments validés, jamais de shell"]
        launcher["Lanceur des applications<br/>deblauncher-run<br/>simple pour limiter le temps de démarrage"]
    end

    subgraph DATA["Dossier de données du Flatpak<br/>~/.var/app/io.github.kekeamd.DebLauncher/<br/>supprimé avec les données du Flatpak"]
        store[("État local<br/>state.json et copie .bak<br/>écriture atomique")]
        work[("Dossier de travail partagé<br/>copies temporaires des .deb")]
        locks[("Verrous et références<br/>nettoyés des processus disparus")]
        icons[("Icônes des applications")]
    end

    subgraph HOST["Hôte Bazzite, session utilisateur"]
        timer["Minuterie d'inactivité<br/>systemd-run --user, unité transitoire<br/>2 minutes par défaut, réglable de 30 s à 1 h"]
        notify["Notifications de l'hôte<br/>erreurs de lancement"]
        desktop[("Menu des applications<br/>fichiers .desktop marqués DebLauncher<br/>TryExec et Exec vers active/files<br/>dans ~/.local/share/applications")]
        distrobox["Distrobox et Podman"]
    end

    subgraph CONTAINERS["Conteneurs Debian"]
        main[("deblauncher<br/>conteneur principal")]
        secondary[("deblauncher-2, deblauncher-3...<br/>conteneurs de secours")]
        apt["APT<br/>paquets et dépendances<br/>dans chaque conteneur"]
    end

    user(("Utilisateur"))
    deb[("Fichier .deb")]
    app["Application lancée depuis le menu"]

    user --> ui
    ui <--> controller
    controller <--> logic
    controller <--> store
    controller -->|"copie le .deb sous un nom généré"| work
    ui <--> portal
    portal <--> deb
    logic <--> bridge
    bridge -->|"exécute sur l'hôte"| helper

    helper <--> work
    helper <--> locks
    helper --> icons
    helper --> desktop
    helper <--> distrobox
    helper -->|"arme la minuterie"| timer

    desktop --> user
    desktop -.->|"TryExec : l'entrée disparaît du menu si le Flatpak est retiré"| launcher
    user --> app
    app -->|"Exec"| launcher
    launcher <--> locks
    launcher -->|"arme ou annule"| timer
    launcher --> notify
    launcher --> distrobox
    timer -->|"à l'échéance"| helper

    distrobox <--> main
    distrobox <--> secondary
    main <--> apt
    secondary <--> apt
```

## Modèle des données

Source : [`current/data-model.mmd`](current/data-model.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Modèle de l'état local (state.json). Écriture atomique : fichier temporaire, puis renommage, avec copie .bak.
classDiagram
    class State {
        +int schema_version
        +Settings settings
        +ContainerRecord[] containers
        +AppRecord[] apps
        +PendingOperation pending_operation
    }

    class Settings {
        +bool deb_association_prompted
        +bool deb_association_enabled
        +int container_idle_stop_seconds
    }

    class ContainerRecord {
        +string name
        +bool primary
        +string image
        +int order
    }

    class AppRecord {
        +string id
        +string display_name
        +string package_name
        +string version
        +string architecture
        +string container_name
        +string status
        +string repair_reason
        +string[] desktop_entry_paths
        +string[] icon_paths
        +string[] data_name_hints
        +string[] data_folders_before
        +string installed_at
        +string updated_at
    }

    class PendingOperation {
        +string type
        +string container_name
        +string package_name
        +string step
        +string[] created_paths
        +string[] created_containers
        +string[] target_paths
        +string previous_version
        +string[] data_paths_to_delete
        +string[] containers_left
        +string[] managed_files
        +string started_at
    }

    State "1" *-- "1" Settings
    State "1" *-- "0..*" ContainerRecord
    State "1" *-- "0..*" AppRecord
    State "1" *-- "0..1" PendingOperation
    ContainerRecord "1" o-- "0..*" AppRecord : contient

    note for State "Règles à toujours respecter : un seul conteneur principal, des noms de conteneurs et des identifiants d'applications uniques, et chaque container_name d'une application désigne un conteneur enregistré."
    note for Settings "La langue n'est pas stockée : l'interface suit la langue du système. container_idle_stop_seconds vaut 120 par défaut et reste borné entre 30 et 3600 secondes. deb_association_prompted passe à vrai après la première proposition ; deb_association_enabled suit le choix de l'utilisateur et reste modifiable dans les réglages."
    note for ContainerRecord "Seuls les conteneurs enregistrés ici (nom en deblauncher ou deblauncher-N) peuvent être arrêtés ou supprimés par DebLauncher. Une seule exception : un conteneur qui porte l'étiquette Podman io.github.kekeamd.DebLauncher=1 et un nom en deblauncher ou deblauncher-N est reconnu comme créé par DebLauncher même s'il n'est plus enregistré (voir activity-startup-reconcile.mmd). Un conteneur sans cette étiquette n'est jamais touché."
    note for AppRecord "Aucun fichier .deb n'est conservé après l'installation. La version est comparée avec les règles de version Debian. status vaut ok ou needs_repair. repair_reason est vide quand status vaut ok ; sinon il vaut container_missing, menu_missing, launcher_path_changed, update_incomplete ou recovered."
    note for AppRecord "desktop_entry_paths et icon_paths sont les fichiers créés à l'installation, ou retrouvés à l'adoption, en chemins absolus : la désinstallation ne supprime rien d'autre. Ils sont vides pour un paquet sans entrée de menu accepté par l'utilisateur. Le .desktop porte aussi les clés X-DebLauncher-Container, X-DebLauncher-Package et X-DebLauncher-Version : elles permettent de reconstruire l'application si l'état local est perdu."
    note for AppRecord "data_name_hints contient des noms relevés à l'installation : nom du paquet, exécutables, identifiant du .desktop, StartupWMClass, nom affiché. Les dossiers de données sont cherchés à la désinstallation par nom et variantes de nom dans ~/.config, ~/.cache, ~/.local/share et ~/.local/state, puis proposés avec leur taille et leur date de dernière modification, décochés par défaut. Rien n'est supprimé sans accord de l'utilisateur."
    note for AppRecord "data_folders_before est facultatif : il contient les dossiers directement sous les quatre racines XDG présents juste avant une installation neuve. À la désinstallation, les dossiers apparus depuis sont proposés dans un second groupe. Il est absent pour une application adoptée ou installée avant ce champ. La suppression totale ne propose que les dossiers trouvés par nom."
    note for PendingOperation "type vaut install, update, uninstall, repair_launcher ou remove_all. Écrit avant la première modification, effacé après la dernière. step vaut running, creating, installing, updating, uninstalling, repairing, removing ou cleanup. created_paths : fichiers de menu et icônes créés pendant une installation, à supprimer en cas d'annulation. created_containers : conteneurs créés par cette opération, notés avant leur création. target_paths : fichiers .desktop à réécrire pendant repair_launcher. previous_version : version à protéger pendant une mise à jour. data_paths_to_delete : dossiers de données cochés ou restant à supprimer (uninstall et remove_all), revérifiés avant chaque suppression, y compris à la reprise. containers_left : conteneurs restant à supprimer pendant une désinstallation (conteneur de secours vide) ou une suppression totale. managed_files : fichiers de menu et icônes restant à supprimer pendant une désinstallation ou une suppression totale. S'il est présent au démarrage, l'opération a été interrompue : voir activity-rollback.mmd."
```

## Vérifications au démarrage

Source : [`current/activity-startup-reconcile.mmd`](current/activity-startup-reconcile.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Ouverture de DebLauncher : vérifier les prérequis, reprendre une opération interrompue, puis comparer l'état enregistré à la réalité.
%% Règle : seules des vérifications peu coûteuses sont faites ici. Aucun conteneur n'est démarré et rien n'est supprimé sans accord.
%% Un état local perdu est compensé : les conteneurs portant l'étiquette DebLauncher sont retrouvés par inspection, puis adoptés, supprimés ou ignorés au choix de l'utilisateur.
%% Le chemin des scripts est stable : app-path est lu dans /.flatpak-info, puis <commit>/files est remplacé par active/files. Le lien active doit pointer vers le commit courant, sinon l'ouverture est bloquée.
flowchart TD
    start["Ouverture de DebLauncher"] --> scripts["À la construction du pont vers l'hôte :<br/>lire app-path dans /.flatpak-info<br/>en déduire le chemin stable active/files<br/>vérifier que active est un lien vers le commit courant<br/>et que les scripts sont exécutables"]
    scripts --> okScripts{"Chemin stable valide<br/>et scripts exécutables ?"}
    okScripts -->|Non| blocked["Écran explicatif<br/>ce qui manque et comment le corriger<br/>aucune action n'est proposée"]
    okScripts -->|Oui| prereq["check_prerequisites(), appelé par l'interface avant startup()<br/>flatpak-spawn --host, distrobox, podman<br/>systemd-run --user et session systemd utilisateur accessible<br/>python3 3.9 ou plus"]
    prereq --> okPrereq{"Tout est disponible ?"}
    okPrereq -->|Non| blocked
    okPrereq -->|Oui| loadState["startup() : lire state.json"]

    loadState --> valid{"Fichier lisible et valide ?"}
    valid -->|Non| bak{"Copie .bak valide ?"}
    bak -->|Oui| restore["Restaurer la copie<br/>prévenir l'utilisateur"]
    bak -->|Non| emptyState["Démarrer avec un état vide<br/>prévenir que l'état local est perdu<br/>les conteneurs existants sont recherchés plus bas"]
    restore --> schema
    emptyState --> schema
    valid -->|Oui| schema{"Version du schéma ?"}

    schema -->|"Plus récente que l'application"| readonly["Mode lecture seule<br/>demander de mettre à jour DebLauncher"]
    schema -->|"Plus ancienne"| migrate["Copier state.json en .bak<br/>puis migrer le schéma"]
    schema -->|Identique| pending
    migrate --> pending
    readonly --> list

    pending{"Journal d'opération non vide ?"} -->|Oui| resume["Reprendre l'opération interrompue<br/>et en informer l'utilisateur<br/>voir activity-rollback.mmd"]
    pending -->|Non| purge
    resume --> purge["Purger les références périmées<br/>processus disparus, et les verrous orphelins"]

    purge --> inspect["Lire l'état réel des conteneurs, étiquettes comprises<br/>sans en démarrer aucun"]
    inspect --> contOk{"Chaque conteneur enregistré existe ?"}
    contOk -->|Non| markMissing["Marquer needs_repair les applications de ce conteneur<br/>raison container_missing<br/>le message explique qu'il faut les réinstaller depuis un .deb"]
    contOk -->|Oui| orphans
    markMissing --> orphans{"Conteneur portant l'étiquette DebLauncher<br/>et absent de l'état local ?"}
    orphans -->|Non| menuOk
    orphans -->|Oui| orphanChoice["Afficher ces conteneurs, inspection seule<br/>nom, taille, date de création<br/>choix pour chacun : Adopter, Supprimer ou Ignorer<br/>Adopter n'est proposé que si le conteneur a au moins un .desktop marqué DebLauncher<br/>sinon Supprimer et Ignorer restent proposés<br/>Adopter : enregistrer le conteneur et reconstruire ses applications<br/>depuis les .desktop marqués DebLauncher, avec les icônes indiquées par leur clé Icon<br/>si elles sont dans le dossier d'icônes de DebLauncher<br/>statut needs_repair, raison recovered<br/>Supprimer : après confirmation explicite, jamais automatique"]
    orphanChoice --> menuOk{"Lanceurs et icônes présents<br/>pour chaque application encore en bon état qui en a un ?"}
    menuOk -->|Non| markMenu["Marquer l'application needs_repair, raison menu_missing<br/>réinstaller avec un .deb régénère le lanceur"]
    menuOk -->|Oui| pathOk{"Pour chaque application encore en bon état,<br/>chemin enregistré dans les .desktop<br/>identique au chemin stable actuel ?"}
    pathOk -->|Non| markPath["Marquer l'application needs_repair, raison launcher_path_changed<br/>proposer de régénérer les .desktop marqués<br/>avec le chemin stable actuel"]
    pathOk -->|Oui| list
    markMenu --> list
    markPath --> list["Afficher la liste des applications<br/>avec leur état et, si à réparer, la raison"]
    list --> assoc{"Association des .deb<br/>déjà proposée ?"}
    assoc -->|Non| propose["Proposer l'association des fichiers .deb<br/>enregistrer le choix dans deb_association_prompted et deb_association_enabled"]
    assoc -->|Oui| ready["Prêt"]
    propose --> ready

    classDef bad fill:#fdecea,stroke:#c0392b,color:#1a1a1a
    classDef good fill:#e8f5e9,stroke:#2e7d32,color:#1a1a1a
    class blocked,readonly bad
    class ready good
```

## Installation d'un `.deb`

Source : [`current/sequence-install.mmd`](current/sequence-install.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Installation d'un .deb. Convention : un bloc « Échec » met fin à l'opération après une annulation propre
%% (voir activity-rollback.mmd). Les étapes suivantes ne sont alors pas exécutées.
%% Aucune installation et aucune création de conteneur n'ont lieu sans l'accord de l'utilisateur.
%% Les .desktop pointent vers le chemin stable active/files du Flatpak, jamais vers le dossier d'un commit.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Sélectionne un fichier .deb
    UI->>CORE: Demande l'installation, avec le chemin fourni par le portail

    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin. Les boutons d'action sont déjà désactivés pendant une opération.
    end
    CORE->>CORE: Copie le .deb dans le dossier de travail sous un nom généré

    CORE->>HOST: Vérifie le conteneur principal
    HOST-->>CORE: Présent ou absent
    opt Conteneur principal absent
        CORE->>HOST: Vérifie l'espace disque libre du dossier de stockage Podman
        HOST-->>CORE: Espace libre ou insuffisant
        opt Échec : espace disque insuffisant
            CORE-->>UI: Erreur explicite, rien n'est créé
        end
        CORE-->>UI: Demande l'accord pour le créer, en indiquant que l'image Debian sera téléchargée si elle n'est pas déjà présente
        U->>UI: Accepte ou refuse
        UI->>CORE: Transmet le choix
        opt Échec : l'utilisateur refuse
            CORE-->>UI: Installation annulée, rien n'a été modifié
        end
        CORE->>CORE: Écrit le journal d'opération, étape creating, avec le conteneur dans created_containers, avant de le créer
        CORE->>HOST: Crée le conteneur principal
        HOST->>DBX: distrobox create, avec l'étiquette Podman DebLauncher
        DBX-->>HOST: Conteneur créé ou erreur
        opt Échec : le conteneur ne peut pas être créé
            CORE-->>UI: Erreur explicite (réseau, image, disque), rien n'est installé
            Note over CORE,UI: Voir activity-rollback.mmd : nettoyage du conteneur éventuel
        end
    end
    CORE->>HOST: Démarre le conteneur principal si nécessaire
    HOST->>DBX: Démarre le conteneur
    DBX-->>HOST: Conteneur prêt
    HOST-->>CORE: Conteneur prêt ou erreur
    opt Échec : Distrobox, Podman ou le réseau est indisponible
        CORE-->>UI: Erreur explicite avec un conseil de correction
    end

    CORE->>HOST: Lit les métadonnées et la liste des fichiers du .deb
    HOST->>DBX: distrobox enter deblauncher -- dpkg-deb -f, -c et -I
    DBX-->>HOST: Nom, version, architecture, fichiers et scripts d'installation
    HOST-->>CORE: Métadonnées validées, avec la présence d'une entrée de menu et de scripts d'installation

    alt Fichier illisible ou pas un paquet Debian
        CORE-->>UI: Refuse avec le message « Ce fichier n'est pas un paquet .deb valide »
    else Architecture incompatible avec le conteneur
        CORE-->>UI: Refuse en indiquant l'architecture attendue
    else Paquet déjà suivi, application en bon état, nouveau .deb plus récent que la version installée
        CORE-->>UI: Propose la mise à jour
        Note over CORE,UI: Voir sequence-update.mmd
    else Paquet déjà suivi, application à réparer, version égale ou plus récente
        CORE-->>UI: Propose la réparation ou la mise à jour
        Note over CORE,UI: La même version est acceptée en priorité pour réparer. Voir sequence-update.mmd
    else Paquet déjà suivi, version refusée
        Note over CORE,UI: Version égale ou plus ancienne pour une application en bon état, ou version plus ancienne pour une application à réparer.
        CORE-->>UI: Refuse avec un message clair
    else Nouveau paquet
        CORE->>HOST: Choisit le conteneur d'installation
        Note over CORE,HOST: Voir activity-conflict.mmd : test dans le principal, puis dans les conteneurs de secours, puis dans un nouveau conteneur après accord de l'utilisateur.
        HOST->>DBX: apt-get --simulate install, dans chaque conteneur testé
        DBX-->>HOST: Résultat de la simulation
        HOST-->>CORE: Conteneur retenu et plan d'installation, ou erreur classée
        opt Échec : aucun conteneur ne convient, erreur indépendante du conteneur, ou création de conteneur refusée
            CORE-->>UI: Erreur explicite, ou annulation confirmée
        end

        CORE-->>UI: Affiche le plan d'installation et demande l'accord
        Note over CORE,UI: Le plan liste le paquet, ses dépendances à télécharger, les paquets mis à jour ou retirés, la taille, la présence de scripts d'installation et l'absence éventuelle d'entrée de menu.
        U->>UI: Accepte ou refuse
        UI->>CORE: Transmet le choix
        opt Échec : l'utilisateur refuse le plan
            CORE-->>UI: Installation annulée, rien n'a été modifié
        end
        opt Le paquet n'a pas d'entrée de menu
            CORE-->>UI: Demande un accord explicite pour installer sans entrée de menu
            U->>UI: Accepte ou refuse
            UI->>CORE: Transmet le choix
            opt Échec : l'utilisateur refuse
                CORE-->>UI: Installation annulée, rien n'a été modifié
            end
        end

        CORE->>CORE: Écrit le journal d'opération, étape installing
        CORE->>HOST: Relève les dossiers XDG présents avant l'installation (list-data-folders)
        HOST-->>CORE: Chemins des dossiers, ou erreur ou trop de dossiers
        Note over CORE,HOST: Relevé facultatif : une erreur ou trop de dossiers ne bloque pas l'installation.
        CORE->>HOST: Installe, sans rafraîchir les index APT depuis la simulation
        HOST->>DBX: Installe les bibliothèques audio de base (si absentes, échec non bloquant)
        HOST->>DBX: apt-get install ./paquet.deb
        HOST->>DBX: apt-mark manual paquet
        opt Échec : l'installation échoue malgré la simulation
            CORE-->>UI: Erreur explicite avec le détail technique
        end

        alt Le paquet a une entrée de menu
            CORE->>HOST: Intègre l'application au menu
            HOST->>DBX: dpkg -L paquet, pour trouver les .desktop et les icônes
            DBX-->>HOST: Liste des fichiers du paquet
            HOST->>MENU: Crée un .desktop marqué DebLauncher pour chaque entrée de menu du paquet (hors NoDisplay et Hidden, sans les actions du clic droit) avec TryExec et Exec vers le script du Flatpak par le chemin stable active/files, et copie l'icône dans le dossier de données du Flatpak. Le .desktop porte aussi les clés X-DebLauncher-Container, X-DebLauncher-Package et X-DebLauncher-Version. Si aucune entrée n'est visible, l'application est enregistrée sans entrée de menu, avec un avertissement.
            opt Échec : le lanceur ou l'icône ne peuvent pas être créés
                CORE-->>UI: Erreur explicite, le paquet est retiré
            end
        else Paquet sans entrée de menu, accepté par l'utilisateur
            CORE->>CORE: Aucune intégration au menu
            Note over CORE,UI: L'application est suivie mais ne peut pas être lancée depuis DebLauncher.
        end

        CORE->>CORE: Relève les indices de noms de l'application
        Note over CORE,UI: Nom du paquet, exécutables, identifiant du .desktop, StartupWMClass, nom affiché. Les dossiers présents avant l'installation sont aussi enregistrés dans data_folders_before, pour proposer les dossiers apparus depuis à la désinstallation.
        CORE->>CORE: Enregistre l'application dans l'état local avec ses indices de noms et ses dossiers présents avant l'installation, statut ok et raison vide, écriture atomique
        opt Échec : l'état local ne peut pas être écrit
            CORE-->>UI: Erreur explicite, le paquet et le lanceur sont retirés
        end
        CORE->>CORE: Efface le journal d'opération
        CORE-->>UI: Installation réussie
    end

    Note over CORE,HOST: Dans tous les cas, succès, refus ou échec, la fin est la même.
    CORE->>HOST: Supprime le .deb temporaire
    HOST->>DBX: apt-get clean
    CORE->>CORE: Libère le verrou d'opération
    CORE->>HOST: Demande l'armement de la minuterie d'inactivité si aucune référence
```

## Mise à jour par un `.deb` plus récent

Source : [`current/sequence-update.mmd`](current/sequence-update.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Mise à jour ou réparation d'une application avec un .deb de version égale ou plus récente.
%% Convention : un bloc « Échec » met fin à l'opération après le traitement décrit dans activity-rollback.mmd.
%% Rien n'est installé sans que l'utilisateur ait vu et accepté le plan.
%% Les métadonnées sont lues dans le conteneur de l'application, jamais dans un autre conteneur.
%% Les .desktop sont réécrits avec le chemin stable actuel active/files, jamais avec un chemin de commit.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Choisit une application et fournit un fichier .deb pour la mise à jour
    UI->>CORE: Demande la mise à jour, avec l'application choisie et le chemin fourni par le portail

    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end
    CORE->>CORE: Copie le .deb dans le dossier de travail sous un nom généré

    CORE->>HOST: Vérifie le conteneur de l'application
    HOST-->>CORE: Présent ou absent
    opt Échec : conteneur de l'application absent
        CORE-->>UI: Explique qu'il faut réinstaller l'application avec ce .deb
        Note over CORE,UI: Voir sequence-install.mmd. Aucun autre conteneur n'est démarré.
    end

    CORE->>HOST: Lit le nom du paquet, la version et l'architecture dans le conteneur de l'application
    HOST->>DBX: Démarre le conteneur de l'application si besoin, puis distrobox enter conteneur -- dpkg-deb -f
    DBX-->>HOST: Nom du paquet, version, architecture
    HOST-->>CORE: Métadonnées, nom validé au format Debian
    CORE->>CORE: Vérifie que le nom correspond à l'application choisie, puis compare la version avec la version installée, selon les règles Debian

    alt Fichier illisible ou pas un paquet Debian
        CORE-->>UI: Refuse avec le message « Ce fichier n'est pas un paquet .deb valide »
    else Le paquet ne correspond pas à l'application choisie
        CORE-->>UI: Refuse et indique le nom du paquet trouvé
    else Architecture incompatible avec celle de l'application
        CORE-->>UI: Refuse en indiquant l'architecture attendue
    else Version refusée
        Note over CORE,UI: Version égale ou plus ancienne pour une application en bon état, ou version plus ancienne pour une application à réparer.
        CORE-->>UI: Refuse la mise à jour et explique pourquoi
    else Version plus récente, ou application à réparer avec version égale
        Note over CORE,UI: Pour une application à réparer, la même version est acceptée en priorité. Une version plus récente est aussi acceptée.
        CORE->>HOST: Vérifie qu'aucune instance de l'application ne tourne
        opt Échec : l'application est en cours d'exécution
            CORE-->>UI: Demande de la fermer avant de réessayer
        end

        CORE->>HOST: Prépare APT dans le conteneur de l'application
        HOST->>DBX: distrobox enter conteneur -- apt-get update
        CORE->>HOST: Simule la mise à jour, ou la réinstallation si la version est égale
        HOST->>DBX: apt-get --simulate install ./nouveau.deb (--reinstall si version égale)
        DBX-->>HOST: Résultat de la simulation
        HOST-->>CORE: Plan de mise à jour ou erreur
        opt Échec : la simulation échoue
            CORE-->>UI: Erreur explicite, l'application reste telle quelle
        end

        CORE-->>UI: Affiche le plan et demande l'accord
        Note over CORE,UI: Le plan indique la version actuelle et la nouvelle, les dépendances à télécharger, les paquets mis à jour ou retirés, la taille et les scripts d'installation.
        U->>UI: Accepte ou refuse
        UI->>CORE: Transmet le choix
        opt Échec : l'utilisateur refuse le plan
            CORE-->>UI: Mise à jour annulée, rien n'a été modifié
        end

        CORE->>CORE: Écrit le journal d'opération, étape updating, avec la version précédente (previous_version)
        CORE->>HOST: Installe, ou réinstalle pour une même version, sans rafraîchir les index APT
        HOST->>DBX: Installe les bibliothèques audio de base (si absentes, échec non bloquant)
        HOST->>DBX: apt-get install ./nouveau.deb (--reinstall si version égale)
        HOST->>DBX: apt-mark manual paquet

        alt Installation réussie
            CORE->>HOST: Relit les fichiers du paquet
            HOST->>DBX: dpkg -L paquet
            DBX-->>HOST: Liste des fichiers du paquet
            CORE->>HOST: Met à jour le lanceur, le .desktop dont X-DebLauncher-Version, et l'icône
            HOST->>MENU: Écrit les nouveaux fichiers avec TryExec et Exec vers active/files, puis retire ceux devenus obsolètes
            opt Échec : le lanceur, le .desktop ou l'icône ne peuvent pas être mis à jour
                CORE-->>UI: Erreur explicite, le paquet est installé et l'application passe needs_repair
                Note over CORE,UI: Voir activity-rollback.mmd : raison update_incomplete
            end
            CORE->>CORE: Met à jour la version, les chemins, les indices de noms, le statut ok et efface la raison dans l'état local, écriture atomique
            opt Échec : l'état local ne peut pas être écrit
                CORE-->>UI: Erreur explicite, le journal d'opération est conservé
                Note over CORE,UI: Voir activity-rollback.mmd : l'application passe needs_repair, raison update_incomplete
            end
            CORE->>CORE: Efface le journal d'opération
            CORE-->>UI: Mise à jour terminée
            Note over CORE,UI: Les données de l'application sont conservées.
        else Échec de l'installation
            CORE->>HOST: Répare dpkg si nécessaire
            HOST->>DBX: dpkg --configure -a puis apt-get -f install
            HOST->>DBX: dpkg-query, pour vérifier la version réellement installée
            DBX-->>HOST: Version et état du paquet
            alt Ancienne version intacte
                CORE-->>UI: Affiche l'erreur et garde l'ancienne version
            else Ancienne version endommagée
                CORE->>CORE: Marque l'application needs_repair, raison update_incomplete
                CORE-->>UI: Explique le problème et propose de réinstaller avec un .deb de même version ou plus récent
            end
        end
    end

    Note over CORE,UI: À la reprise, si la nouvelle version est installée et que les .desktop portent cette version et le chemin stable, la mise à jour se termine vers l'avant.
    Note over CORE,HOST: Dans tous les cas, la fin est la même.
    CORE->>HOST: Supprime le .deb temporaire
    HOST->>DBX: apt-get clean
    CORE->>CORE: Efface le journal s'il reste et libère le verrou d'opération
    CORE->>HOST: Demande l'armement de la minuterie d'inactivité si aucune référence
```

## Régénération d'un lanceur

Source : [`current/sequence-repair-launcher.mmd`](current/sequence-repair-launcher.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Régénération du lanceur d'une application dont le chemin a changé.
%% Convention : un bloc « Échec » met fin à l'opération après le traitement décrit dans activity-rollback.mmd.
%% Toute modification prend le verrou d'opération et écrit le journal avant de commencer.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant MENU as Menu des applications

    U->>UI: Choisit « Régénérer le lanceur » sur une application à réparer
    UI->>CORE: Demande la régénération du lanceur

    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end

    CORE->>CORE: Vérifie que l'application est needs_repair avec la raison launcher_path_changed
    opt Échec : autre raison ou application en bon état
        CORE-->>UI: Refuse et indique qu'il faut réinstaller avec un .deb
        CORE->>CORE: Libère le verrou d'opération
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Vérifie qu'aucune instance de l'application ne tourne
    HOST-->>CORE: Aucune instance ou application en cours d'exécution
    opt Échec : l'application est en cours d'exécution
        CORE-->>UI: Demande de la fermer avant de réessayer
        CORE->>CORE: Libère le verrou d'opération
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Vérifie le chemin stable actuel et que les .desktop enregistrés existent, sont lisibles et marqués DebLauncher
    HOST-->>CORE: Chemin stable valide et contenu des .desktop, ou erreur
    opt Échec : chemin stable invalide ou lanceur absent ou invalide
        CORE-->>UI: Erreur explicite, réinstaller l'application avec un .deb
        CORE->>CORE: Libère le verrou d'opération
        Note over UI,CORE: Fin, l'application reste needs_repair
    end

    CORE->>CORE: Écrit le journal d'opération, type repair_launcher, avec target_paths
    CORE->>HOST: Réécrit chaque .desktop avec TryExec et Exec vers le chemin stable actuel, écriture atomique
    HOST->>MENU: Remplace les .desktop un par un, sans toucher aux autres clés
    HOST-->>CORE: Fichiers réécrits ou erreur
    opt Échec de l'écriture d'un .desktop
        CORE-->>UI: Erreur explicite, l'application reste needs_repair
        Note over CORE,UI: Voir activity-rollback.mmd : reprise de la réécriture
    end

    CORE->>CORE: Passe l'application ok et efface la raison, écriture atomique
    opt Échec : l'état local ne peut pas être écrit
        CORE-->>UI: Erreur explicite, le journal d'opération est conservé
        Note over CORE,UI: Voir activity-rollback.mmd
    end
    CORE->>CORE: Efface le journal d'opération et libère le verrou
    CORE-->>UI: Lanceur régénéré
```

## Désinstallation et choix des données

Source : [`current/sequence-uninstall.mmd`](current/sequence-uninstall.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Désinstallation. Convention : un bloc « Échec » avant toute modification met fin à l'opération sans rien changer.
%% Après la première modification, une désinstallation ne s'annule pas : elle se termine vers l'avant
%% (voir activity-rollback.mmd). Toutes les étapes sont alors répétables sans danger.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Choisit une application et demande la désinstallation
    UI->>CORE: Demande la désinstallation

    Note over CORE,UI: Phase 1 : préparer
    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Vérifie qu'aucune instance de l'application ne tourne
    opt Échec : l'application est en cours d'exécution
        CORE-->>UI: Demande de la fermer avant de réessayer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Démarre le conteneur de l'application si besoin
    HOST->>DBX: distrobox enter conteneur -- vérification d'APT
    opt Échec : le conteneur ne démarre pas
        CORE-->>UI: Erreur explicite, rien n'a été modifié
        CORE->>CORE: Libère le verrou d'opération
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Simule la désinstallation, autoremove compris
    HOST->>DBX: apt-get --simulate remove --purge --auto-remove paquet
    DBX-->>HOST: Paquets qui seraient retirés
    HOST-->>CORE: Plan de désinstallation, ou erreur
    Note over CORE,HOST: Cette simulation donne le même résultat que remove --purge suivi de autoremove --purge. Elle ne modifie rien.
    opt Échec : la simulation échoue
        CORE-->>UI: Erreur explicite, l'application reste installée
        CORE->>CORE: Libère le verrou d'opération
        CORE->>HOST: Demande l'armement de la minuterie d'inactivité si aucune référence
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Cherche les dossiers de données par nom, variantes de nom et dossiers apparus depuis l'installation
    Note over CORE,HOST: Dossiers directement sous ~/.config, ~/.cache, ~/.local/share et ~/.local/state. Les noms réservés par une autre application suivie sont écartés des deux groupes.
    HOST-->>CORE: Dossiers du groupe « nom » et, si data_folders_before existe, dossiers apparus depuis, avec leur taille et leur date
    CORE->>CORE: Contrôle chaque chemin
    CORE->>CORE: Libère le verrou d'opération
    CORE-->>UI: Affiche la confirmation : les paquets retirés, les groupes « Dossiers trouvés par nom » et « Dossiers créés depuis l'installation », décochés par défaut, et l'avertissement sur le trousseau et les dossiers des projets
    U->>UI: Confirme la désinstallation et coche ou non des dossiers de données
    UI->>CORE: Transmet le choix

    Note over CORE,UI: Phase 2 : exécuter
    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end

    CORE->>CORE: Revérifie que l'application a la même version et le même conteneur que lors de la préparation
    opt Échec : l'application a changé
        CORE-->>UI: Refuse et demande de recommencer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Refait la recherche des dossiers de données avec les mêmes indices, les mêmes noms réservés et les mêmes data_folders_before
    HOST-->>CORE: Dossiers proposés dans les deux groupes
    CORE->>CORE: Revérifie que chaque dossier demandé est dans le résultat
    opt Échec : un chemin demandé n'est plus proposé
        CORE-->>UI: Refuse avec data_path_not_allowed, rien n'est modifié
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Vérifie qu'aucune instance de l'application ne tourne
    opt Échec : l'application est en cours d'exécution
        CORE-->>UI: Demande de la fermer avant de réessayer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>CORE: Écrit le journal d'opération, type désinstallation, avec data_paths_to_delete
    CORE->>HOST: Désinstalle le paquet
    HOST->>DBX: apt-get remove --purge paquet
    DBX-->>HOST: Paquet retiré, déjà absent ou erreur
    HOST-->>CORE: Résultat
    alt Paquet retiré ou déjà absent
        HOST->>DBX: apt-get autoremove --purge
        HOST->>DBX: apt-get clean

        opt L'application a une entrée de menu
            CORE->>HOST: Retire l'intégration au menu
            HOST->>MENU: Supprime exactement les fichiers listés dans l'enregistrement : .desktop et icône
        end
        CORE->>CORE: Retire l'application de l'état local, écriture atomique

        alt Suppression des données demandée
            loop Pour chaque dossier de data_paths_to_delete
                CORE->>CORE: Revérifie le chemin juste avant de supprimer
                CORE->>HOST: Supprime ce dossier
                alt Dossier supprimé
                    CORE->>CORE: Retire le dossier de data_paths_to_delete
                else Échec : le dossier ne peut pas être supprimé
                    CORE->>CORE: Le garde dans data_paths_to_delete et note l'erreur
                end
            end
        else Données à conserver
            Note over CORE: Aucun dossier de données n'est supprimé.
        end

        alt Conteneur de secours devenu vide
            CORE->>HOST: Vérifie conteneur non principal, aucune application enregistrée, aucune référence
            CORE->>HOST: Arrête et détruit le conteneur de secours
            HOST->>DBX: distrobox stop puis distrobox rm
            CORE->>CORE: Retire l'enregistrement du conteneur, écriture atomique
        else Conteneur principal ou conteneur encore utilisé
            CORE->>HOST: Demande l'armement de la minuterie d'inactivité si aucune référence
        end

        alt data_paths_to_delete vide
            CORE->>CORE: Efface le journal d'opération et libère le verrou
        else Des dossiers de données restent
            CORE-->>UI: Indique lesquels sont restés, l'application est bien désinstallée
            CORE->>CORE: Conserve le journal pour réessayer et libère le verrou
        end
    else Échec de la désinstallation du paquet
        CORE-->>UI: Erreur explicite, l'application n'est pas entièrement désinstallée
        Note over UI,CORE: Voir activity-rollback.mmd : l'opération reste dans le journal et sera reprise
    end
```

## Suppression de DebLauncher et de ce qu'il a créé

Source : [`current/sequence-remove-all.mmd`](current/sequence-remove-all.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Suppression de DebLauncher et de tout ce qu'il a créé hors de son dossier Flatpak. À faire avant de désinstaller le Flatpak.
%% Convention : un bloc « Échec » avant toute modification met fin à l'opération sans rien changer.
%% Après la première modification, la suppression se termine vers l'avant (voir activity-rollback.mmd) :
%% chaque étape est répétable sans danger.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Demande de supprimer DebLauncher et tout ce qu'il a créé
    UI->>CORE: Demande la suppression totale

    Note over CORE,UI: Phase 1 : préparer
    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end

    CORE->>HOST: Cherche les conteneurs portant l'étiquette DebLauncher et absents de l'état local
    HOST-->>CORE: Liste des conteneurs non suivis, inspection seule
    CORE->>HOST: Vérifie qu'aucune application installée ne tourne, dans les conteneurs suivis ou non
    opt Échec : des applications tournent
        CORE-->>UI: Liste les applications à fermer avant de réessayer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Cherche les dossiers de données par nom et variantes de nom seulement
    HOST-->>CORE: Dossiers trouvés par nom avec leur taille et leur date, sans groupe « nouveau »
    CORE->>CORE: Libère le verrou d'opération
    CORE-->>UI: Affiche le résumé : applications, conteneurs dont ceux qui ne sont plus suivis, entrées de menu, et dossiers trouvés par nom décochés par défaut
    Note over CORE,UI: Applications, conteneurs, entrées de menu et icônes sont toujours supprimés. Seules les données des applications se choisissent. Un conteneur sans l'étiquette DebLauncher n'est jamais touché.
    U->>UI: Confirme avec un bouton d'action destructive, et coche ou non des dossiers de données
    UI->>CORE: Transmet le choix

    Note over CORE,UI: Phase 2 : exécuter
    CORE->>CORE: Prend le verrou d'opération, un seul changement à la fois
    opt Échec : une autre opération est en cours
        CORE-->>UI: Refuse avec le message « Une opération est en cours, patientez »
        Note over UI,CORE: Fin
    end

    CORE->>CORE: Revérifie que les applications et les conteneurs n'ont pas changé depuis la préparation
    opt Échec : quelque chose a changé
        CORE-->>UI: Refuse et demande de recommencer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Refait la recherche des dossiers de données par nom et variantes, sans groupe « nouveau »
    HOST-->>CORE: Dossiers proposés par nom
    CORE->>CORE: Revérifie que chaque dossier demandé est dans le résultat
    opt Échec : un chemin demandé n'est plus proposé
        CORE-->>UI: Refuse avec data_path_not_allowed, rien n'est modifié
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>HOST: Revérifie qu'aucune application installée ne tourne, dans les conteneurs suivis ou non
    opt Échec : des applications tournent
        CORE-->>UI: Liste les applications à fermer avant de réessayer
        Note over UI,CORE: Fin, le verrou est libéré
    end

    CORE->>CORE: Écrit le journal d'opération, type remove_all<br/>avec data_paths_to_delete et containers_left
    loop Pour chaque conteneur, suivi ou étiqueté DebLauncher
        CORE->>HOST: Arrête et détruit le conteneur
        HOST->>DBX: distrobox stop puis distrobox rm
        opt Échec : le conteneur ne peut pas être supprimé
            CORE->>CORE: Le conteneur reste dans containers_left du journal, on continue avec les autres
        end
        CORE->>CORE: Retire de containers_left chaque conteneur supprimé
    end

    CORE->>HOST: Retire toutes les entrées de menu et les icônes
    HOST->>MENU: Supprime exactement les fichiers listés dans l'état local, et les .desktop marqués DebLauncher restés sans enregistrement

    opt Suppression des données demandée
        loop Pour chaque dossier de data_paths_to_delete
            CORE->>CORE: Revérifie le chemin juste avant de supprimer
            CORE->>HOST: Supprime ce dossier
            alt Dossier supprimé
                CORE->>CORE: Retire le dossier de data_paths_to_delete
            else Échec : le dossier ne peut pas être supprimé
                CORE->>CORE: Le garde dans data_paths_to_delete et note l'erreur
            end
        end
    end

    alt containers_left vide et data_paths_to_delete vide
        CORE->>CORE: Vide l'état local et efface le journal d'opération, écriture atomique
        CORE-->>UI: Suppression terminée
        Note over CORE,UI: Il ne reste plus rien hors du dossier du Flatpak. Pour finir, désinstaller le Flatpak avec l'option de suppression de ses données.
    else Des conteneurs ou des dossiers de données restent
        CORE->>CORE: Met à jour l'état local sans effacer le journal, écriture atomique
        CORE->>HOST: Demande l'armement de la minuterie pour les conteneurs restants sans référence
        CORE-->>UI: Indique ce qui reste et propose de réessayer, le journal est conservé
    end
    CORE->>CORE: Libère le verrou d'opération
```

## Démarrage et arrêt d'un conteneur

Source : [`current/sequence-launch-stop.mmd`](current/sequence-launch-stop.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Lancement d'une application, arrêt différé du conteneur, et comportement face aux cas tordus
%% (plantage du lanceur, application détachée, lancement pendant un arrêt, opération en cours).
sequenceDiagram
    actor U as Utilisateur
    participant MENU as Menu des applications
    participant RUN as Lanceur deblauncher-run
    participant LOCK as Verrous et références
    participant TMR as Minuterie d'inactivité
    participant DBX as Distrobox
    participant APP as Application dans le conteneur
    participant NOTIF as Notifications

    Note over RUN,NOTIF: Le conteneur et la commande sont écrits dans le .desktop, donc le lancement ne dépend pas de l'état local. Le lanceur appartient au Flatpak et Exec utilise le chemin stable active/files : l'entrée reste valide après flatpak update, et disparaît si le Flatpak est désinstallé.
    Note over RUN,NOTIF: Un bloc d'échec se termine toujours par une notification, car il n'y a pas de fenêtre DebLauncher à ce moment.

    U->>MENU: Clique sur une application installée
    MENU->>RUN: Lance le script du Flatpak avec le conteneur et la commande d'origine
    RUN->>LOCK: Demande le verrou du conteneur, attente limitée

    alt Verrou non obtenu dans le délai
        RUN->>NOTIF: Le conteneur est occupé, réessayez dans un instant
        Note over RUN,NOTIF: Fin
    else Verrou obtenu
        LOCK->>LOCK: Supprime les références périmées, processus disparu ou PID réutilisé
        Note over RUN,LOCK: Opération active : verrou d'opération tenu. Sans verrou, le journal vient d'une opération interrompue : pour une suppression totale, le lancement est refusé si le conteneur reste à supprimer, ou si la liste des conteneurs restants est absente ou vide hors cleanup. Pour les autres opérations, seule l'application concernée est bloquée, jamais à l'étape cleanup.
        alt Opération active (verrou tenu) sur ce conteneur ou sans conteneur, journal interrompu de cette application hors cleanup, ou suppression totale interrompue avec ce conteneur restant ou sans conteneur restant hors cleanup
            RUN->>NOTIF: Une opération est en cours sur ce conteneur ou cette application, réessayez plus tard
            RUN->>LOCK: Libère le verrou
            Note over RUN,NOTIF: Fin
        else Lancement possible
            RUN->>LOCK: Ajoute une référence avec PID, heure de démarrage du processus et application
            RUN->>TMR: Annule la minuterie d'inactivité
            opt Conteneur arrêté
                RUN->>DBX: Démarre le conteneur
                DBX-->>RUN: Conteneur prêt ou erreur
            end
            opt Échec du démarrage du conteneur
                RUN->>LOCK: Retire la référence et libère le verrou
                RUN->>NOTIF: Impossible de démarrer le conteneur, avec le détail technique
                Note over RUN,NOTIF: Fin
            end
            RUN->>LOCK: Libère le verrou
            RUN->>APP: Lance l'application avec distrobox enter
            APP-->>RUN: La sortie d'erreur est recopiée sur stderr

            U->>APP: Utilise l'application
            APP-->>RUN: L'application se termine avec un code de sortie

            opt Échec du lancement
                alt Bibliothèque manquante
                    RUN->>NOTIF: L'application ne peut pas démarrer : la bibliothèque manque dans le conteneur
                else Sortie en erreur dans les premières secondes
                    RUN->>NOTIF: L'application s'est fermée de façon inattendue, avec la dernière ligne d'erreur
                end
            end

            RUN->>LOCK: Demande le verrou, retire sa référence
            alt D'autres références, ou une opération bloque ce lancement
                LOCK->>LOCK: Ne rien arrêter
            else Plus aucune référence et aucune opération bloquante
                RUN->>TMR: Arme la minuterie d'inactivité
                Note over TMR: Un lancement pendant la minuterie l'annule. Armer une minuterie annule d'abord celles en attente pour ce conteneur. Durée par défaut : 2 minutes, réglable.
            end
            RUN->>LOCK: Libère le verrou
        end
    end

    Note over TMR,DBX: À l'échéance de la minuterie
    TMR->>LOCK: Demande le verrou du conteneur
    alt Verrou non obtenu dans le délai
        TMR->>TMR: Réarme la minuterie, ne rien arrêter
    else Verrou obtenu
        LOCK->>LOCK: Supprime les références périmées
        alt Une référence ou une opération existe
            TMR->>TMR: Ne rien arrêter
        else Aucune référence ni opération
            TMR->>DBX: Liste les processus du conteneur, hors processus de base
            alt Des processus tournent encore, application détachée
                TMR->>TMR: Réarme la minuterie
            else Plus rien ne tourne
                TMR->>DBX: Arrête le conteneur, verrou conservé
                DBX-->>TMR: Conteneur arrêté ou erreur
                Note over TMR,DBX: En cas d'erreur d'arrêt, l'erreur est journalisée et une nouvelle tentative a lieu à la minuterie suivante.
            end
        end
        TMR->>LOCK: Libère le verrou
    end
    Note over LOCK: Un lancement qui arrive pendant l'arrêt attend la libération du verrou, puis redémarre le conteneur.
```

## Choix du conteneur en cas de conflit

Source : [`current/activity-conflict.mmd`](current/activity-conflict.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Choix du conteneur d'installation. Principe : on ne crée un conteneur que si le problème peut vraiment
%% être résolu par un conteneur propre, et seulement avec l'accord de l'utilisateur.
flowchart TD
    start["Demande d'installation d'un .deb"] --> meta["Lire le nom, la version et l'architecture du paquet"]
    meta --> valid{"Fichier valide<br/>et architecture compatible ?"}
    valid -->|Non| errFile["Refuser avec un message clair<br/>rien n'est créé"]
    valid -->|Oui| testMain["Dans le conteneur principal<br/>démarrer si besoin, apt-get update puis apt-get --simulate install"]

    testMain --> classMain{"Résultat de la simulation ?"}
    classMain -->|Succès sans retirer d'application suivie| chosenMain["Conteneur principal retenu"]
    classMain -->|"Erreur indépendante du conteneur"| errOther["Arrêter tout de suite et afficher la cause<br/>réseau, disque plein, fichier corrompu, verrou dpkg"]
    classMain -->|"Conflit ou dépendances non satisfaites"| next{"Reste-t-il un conteneur de secours à tester ?"}
    classMain -->|"Succès mais retire une application suivie"| next

    next -->|Oui| scan["Tester le prochain conteneur de secours dans l'ordre croissant<br/>démarrer le conteneur si besoin, apt-get update puis apt-get --simulate install"]
    scan --> classSec{"Résultat dans ce conteneur ?"}
    classSec -->|Succès sans retirer d'application suivie| chosenOther["Conteneur de secours retenu"]
    classSec -->|"Erreur indépendante du conteneur"| errOther
    classSec -->|"Conflit ou dépendances non satisfaites"| next
    classSec -->|"Succès mais retire une application suivie"| next

    next -->|Non| space{"Assez d'espace disque ?"}
    space -->|Non| errOther
    space -->|Oui| ask{"L'utilisateur accepte-t-il de créer<br/>un nouveau conteneur et de télécharger l'image ?"}
    ask -->|Non| cancelUser["Installation annulée à la demande de l'utilisateur<br/>rien n'a été modifié"]
    ask -->|Oui| journal["Noter le nom du conteneur dans created_containers du journal<br/>avant de le créer"]
    journal --> create["Créer un nouveau conteneur deblauncher-N<br/>N = plus petit numéro libre à partir de 2<br/>avec l'étiquette Podman DebLauncher"]
    create --> createOk{"Création réussie ?"}
    createOk -->|Non| destroyPartial["Détruire immédiatement tout conteneur partiel créé"]
    destroyPartial --> errCreate["Afficher l'erreur de création<br/>réseau, image ou disque : rien n'est installé"]
    createOk -->|Oui| testNew["Dans le nouveau conteneur<br/>apt-get update puis apt-get --simulate install"]
    testNew --> okNew{"Simulation réussie<br/>sans retirer d'application suivie ?"}
    okNew -->|Oui| chosenNew["Nouveau conteneur retenu"]
    okNew -->|Non| destroy["Détruire immédiatement le nouveau conteneur"]
    destroy --> errNew["Afficher l'erreur<br/>un conteneur propre échoue aussi, le paquet n'est pas installable sur cette base Debian"]

    chosenMain --> plan
    chosenOther --> plan
    chosenNew --> plan["Afficher le plan d'installation<br/>paquet, dépendances à télécharger, paquets mis à jour ou retirés,<br/>taille, scripts d'installation, absence d'entrée de menu"]
    plan --> accept{"L'utilisateur accepte le plan ?"}
    accept -->|Non| cancelUser
    accept -->|Oui| install["Installer dans le conteneur retenu<br/>sans rafraîchir les index depuis la simulation"]
    install --> save["Enregistrer l'application et son conteneur"]
    save --> idle["Programmer l'arrêt du conteneur retenu s'il est inactif<br/>et de chaque conteneur de secours démarré pour les tests<br/>s'il n'a aucune référence"]

    errFile --> rollback["Annulation propre<br/>voir activity-rollback.mmd"]
    errOther --> rollback
    errNew --> rollback
    errCreate --> rollback
    cancelUser --> rollback
    rollback --> show["Informer l'utilisateur<br/>erreur expliquée, ou simple confirmation d'annulation"]

    uninstall["Désinstallation d'une application"] --> empty{"Conteneur de secours<br/>sans aucune application enregistrée ?"}
    empty -->|Non| keep["Conserver le conteneur pour les autres applications"]
    empty -->|Oui| safe{"Conteneur non principal,<br/>aucune référence, aucune opération en cours ?"}
    safe -->|Non| keep
    safe -->|Oui| remove["Arrêter puis détruire le conteneur<br/>et retirer son enregistrement"]

    classDef bad fill:#fdecea,stroke:#c0392b,color:#1a1a1a
    classDef good fill:#e8f5e9,stroke:#2e7d32,color:#1a1a1a
    class errFile,errOther,errNew,errCreate,show bad
    class chosenMain,chosenOther,chosenNew,save good
```

## Annulation et reprise après un échec

Source : [`current/activity-rollback.mmd`](current/activity-rollback.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% Que faire quand une opération échoue, est refusée par l'utilisateur ou est interrompue (plantage, coupure, fermeture brutale).
%% Principe : on lit le journal d'opération, qui dit exactement ce qui a été fait, et on ne défait que cela.
%% Installation : on annule. Mise à jour : on garde l'ancienne version si elle est intacte, sinon l'application passe à réparer.
%% Réparation de lanceur : on termine la réécriture. Désinstallation et suppression totale : on les termine.
flowchart TD
    fail["Une étape échoue, l'utilisateur refuse<br/>ou l'application a été interrompue"] --> read["Lire le journal d'opération<br/>type, étape atteinte, éléments créés"]
    nextOp["Une nouvelle opération reprend d'abord le journal restant, et refuse de démarrer s'il ne peut pas être terminé, sauf les réglages et la suppression totale, qui reprend les éléments restants."] -.-> read
    read --> kind{"Type d'opération ?"}

    kind -->|Installation| i1{"Paquet installé<br/>même partiellement ?"}
    i1 -->|Oui| i2["Réparer dpkg<br/>dpkg --configure -a puis apt-get -f install"]
    i2 --> i3["Supprimer le paquet<br/>apt-get remove --purge puis autoremove"]
    i1 -->|Non| i4
    i3 --> i4{"Fichiers de menu ou icône déjà créés ?"}
    i4 -->|Oui| i5["Supprimer exactement les fichiers notés dans le journal<br/>et tout .desktop marqué DebLauncher dont X-DebLauncher-Container et X-DebLauncher-Package correspondent au journal,<br/>si aucune application de l'état ne le référence"]
    i4 -->|Non| i6
    i5 --> i6{"Conteneur de created_containers<br/>et sans aucune application ?"}
    i6 -->|Oui| i7["Arrêter puis détruire ce conteneur<br/>s'il existe et porte l'étiquette DebLauncher<br/>la création a pu être interrompue"]
    i6 -->|Non| clean

    kind -->|"Mise à jour"| u1["Réparer dpkg<br/>dpkg --configure -a puis apt-get -f install"]
    u1 --> u2{"Version previous_version du journal<br/>toujours installée et en bon état ?"}
    u2 -->|Oui| u3["Ne rien changer à l'application<br/>signaler seulement l'échec"]
    u2 -->|Non| u2b{"Nouvelle version installée<br/>et en bon état ?"}
    u2b -->|Non| u4["Marquer l'application needs_repair, raison update_incomplete<br/>proposer de réinstaller avec un .deb"]
    u2b -->|Oui| u5["Mettre à jour la version enregistrée<br/>si les .desktop portent cette version et le chemin stable : statut ok<br/>sinon marquer needs_repair, raison update_incomplete"]

    kind -->|"Désinstallation"| d1["Ne rien annuler<br/>la désinstallation se termine vers l'avant"]
    d1 --> d2["Reprendre les étapes restantes<br/>chacune est répétable sans danger<br/>paquet, menu, état, données cochées de data_paths_to_delete revérifiées une à une, conteneur vide"]

    kind -->|"Suppression totale"| w1["Ne rien annuler<br/>la suppression se termine vers l'avant"]
    w1 --> w2["Reprendre les étapes restantes<br/>conteneurs de containers_left, entrées de menu, icônes,<br/>données de data_paths_to_delete revérifiées une à une"]

    kind -->|"Réparation de lanceur"| r1["Réécrire les .desktop de target_paths<br/>avec le chemin stable actuel, écriture atomique<br/>chaque écriture est répétable sans danger"]
    r1 --> r2{"Tous les .desktop sont réécrits ?"}
    r2 -->|Oui| r3["Passer l'application ok, effacer la raison<br/>écriture atomique"]
    r2 -->|Non| r4["Garder needs_repair, raison launcher_path_changed<br/>signaler l'échec"]

    i7 --> clean
    u3 --> clean
    u4 --> clean
    u5 --> clean
    r3 --> clean
    r4 --> clean
    d2 --> clean
    w2 --> clean

    clean["Supprimer le .deb temporaire<br/>libérer le verrou d'opération<br/>demander l'armement de la minuterie si un conteneur tourne sans référence"] --> done{"Tout a été défait ou terminé ?"}
    done -->|Oui| okEnd["Effacer le journal d'opération"]
    done -->|Non| keepJ["Conserver le journal<br/>signaler l'opération non résolue dans StartupReport<br/>installation : signaler seulement, aucune application à marquer<br/>mise à jour : marquer needs_repair, raison update_incomplete<br/>réparation de lanceur : garder needs_repair, raison launcher_path_changed<br/>désinstallation et suppression totale : signaler les éléments restants<br/>reprendre au prochain démarrage"]
    okEnd --> msg["Informer l'utilisateur<br/>erreur expliquée et conseil, ou simple confirmation d'annulation après un refus"]
    keepJ --> msg

    classDef bad fill:#fdecea,stroke:#c0392b,color:#1a1a1a
    classDef good fill:#e8f5e9,stroke:#2e7d32,color:#1a1a1a
    classDef note fill:#f5f5f5,stroke:#888888,color:#1a1a1a
    class fail,keepJ bad
    class okEnd,u3,u5 good
    class nextOp note
```

## États d'un conteneur

Source : [`current/states-container.mmd`](current/states-container.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
%% États d'un conteneur Debian géré par DebLauncher. L'état réel est toujours relu depuis Podman, jamais supposé.
stateDiagram-v2
    state "Inspection de l'état réel" as Inspecting
    state "Absent" as Absent
    state "Création en cours" as Creating
    state "Démarrage en cours" as Starting
    state "En marche, inactif" as Idle
    state "En marche, utilisé" as Busy
    state "Arrêt en cours" as Stopping
    state "Arrêté" as Stopped
    state "Suppression en cours" as Removing

    [*] --> Inspecting
    Inspecting --> Absent: Conteneur introuvable
    Inspecting --> Stopped: Conteneur présent et arrêté
    Inspecting --> Idle: En marche, aucune référence
    Inspecting --> Busy: En marche, références actives

    Absent --> Creating: Besoin d'un conteneur, après accord de l'utilisateur
    Creating --> Starting: Conteneur créé
    Creating --> Absent: Échec de création, résidus nettoyés
    Starting --> Idle: Démarrage terminé, aucune référence
    Starting --> Busy: Démarrage terminé, références présentes
    Starting --> Stopped: Échec du démarrage, erreur signalée
    Stopped --> Starting: Installation, mise à jour, désinstallation ou lancement

    Idle --> Busy: Application lancée ou opération en cours
    Busy --> Idle: Dernière application terminée ou opération finie
    Idle --> Idle: Processus détachés détectés, minuterie réarmée
    Idle --> Stopping: Fin de la minuterie, vérifications réussies
    Idle --> Stopping: Suppression totale, arrêt demandé
    Busy --> Stopping: Suppression totale, aucune application en cours
    Stopping --> Stopped: Arrêt confirmé
    Stopping --> Removing: Arrêt confirmé pour suppression totale
    Stopping --> Idle: Échec de l'arrêt, nouvelle tentative plus tard ou suppression abandonnée

    Idle --> Stopped: Arrêt externe, par exemple redémarrage ou commande manuelle
    Busy --> Stopped: Arrêt externe, références périmées purgées

    Stopped --> Removing: Conteneur de secours vide ou suppression totale
    Removing --> Absent: Conteneur supprimé
    Removing --> Stopped: Échec de la suppression, erreur signalée

    note right of Idle
        Aucun conteneur ne démarre à l'ouverture de la session.
        La minuterie est annulée si une application démarre.
    end note

    note right of Busy
        Un conteneur utilisé n'est jamais arrêté
        ni supprimé automatiquement.
    end note

    note right of Stopping
        Un lancement pendant l'arrêt attend la fin,
        puis le conteneur redémarre, sauf pendant une suppression totale.
    end note

    note right of Absent
        La suppression d'un conteneur annule d'abord
        ses minuteries d'inactivité.
        Si le conteneur est enregistré dans l'état local
        mais absent ici, voir activity-startup-reconcile.mmd.
    end note
```
