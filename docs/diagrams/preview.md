<!-- Fichier réalisé avec une assistance IA. -->

# Aperçu des diagrammes de DebLauncher

GitHub affiche les diagrammes ci-dessous à partir des sources Mermaid placées dans `current/`.

## Cas d'utilisation

Source : [`current/use-cases.mmd`](current/use-cases.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
flowchart LR
    user(("Utilisateur"))
    menu(("Menu des applications"))
    system(("Système"))

    subgraph DL["DebLauncher"]
        uc_install["Installer un fichier .deb"]
        uc_update["Mettre à jour une application avec un .deb plus récent"]
        uc_uninstall["Désinstaller une application"]
        uc_data["Choisir de supprimer ou de conserver les données"]
        uc_list["Voir les applications installées"]
        uc_launch["Lancer une application"]
        uc_stop["Arrêter le conteneur inactif"]
        uc_assoc["Proposer l'association des fichiers .deb"]
        uc_conflict["Utiliser un autre conteneur en cas de conflit"]
    end

    distrobox[("Distrobox et Podman")]
    apt[("APT dans le conteneur")]

    user --> uc_install
    user --> uc_update
    user --> uc_uninstall
    user --> uc_list
    user --> uc_assoc
    menu --> uc_launch
    system --> uc_stop

    uc_install -.->|"inclut"| uc_conflict
    uc_uninstall -.->|"inclut"| uc_data

    uc_install --> apt
    uc_update --> apt
    uc_uninstall --> apt
    apt --> distrobox
    uc_launch --> distrobox
    uc_stop --> distrobox
```

## Composants

Source : [`current/components.mmd`](current/components.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
flowchart TB
    subgraph FLATPAK["Application Flatpak io.github.kekeamd.DebLauncher"]
        ui["Interface GTK4 et Libadwaita<br/>fichiers Blueprint"]
        controller["Contrôleur de l'application<br/>Python"]
        logic["Cœur métier<br/>versions, état, conteneurs"]
        bridge["Pont vers l'hôte<br/>flatpak-spawn --host"]
        store[("État local<br/>JSON dans le dossier Flatpak")]
        portal["Portails XDG<br/>sélecteur de fichiers, notifications"]
    end

    subgraph HOST["Hôte Bazzite, session utilisateur"]
        helper["Assistant hôte<br/>deblauncher-host"]
        launcher["Lanceur des applications<br/>deblauncher-run"]
        desktop[("Menu des applications<br/>fichiers .desktop et icônes")]
        work[("Dossier de travail partagé<br/>copies temporaires des .deb")]
        distrobox["Distrobox et Podman"]
    end

    subgraph CONTAINERS["Conteneurs Debian"]
        main[("deblauncher<br/>conteneur principal")]
        secondary[("deblauncher-2, deblauncher-3...<br/>conteneurs de secours")]
        apt["APT<br/>paquets et dépendances"]
    end

    user(("Utilisateur"))
    deb[("Fichier .deb")]
    app["Application lancée depuis le menu"]

    user --> ui
    ui <--> controller
    controller <--> logic
    controller <--> store
    ui <--> portal
    portal <--> deb
    logic <--> bridge
    bridge <--> helper
    helper <--> work
    helper <--> distrobox
    helper --> desktop
    helper --> launcher
    desktop --> user
    user --> app
    app --> launcher
    launcher --> distrobox
    distrobox <--> main
    distrobox <--> secondary
    main <--> apt
    secondary <--> apt
```

## Modèle des données

Source : [`current/data-model.mmd`](current/data-model.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
classDiagram
    class State {
        +int schema_version
        +Settings settings
        +ContainerRecord[] containers
        +AppRecord[] apps
    }

    class Settings {
        +string language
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
        +string[] desktop_entry_paths
        +string[] icon_paths
        +string[] data_candidate_paths
        +string installed_at
        +string updated_at
    }

    State "1" *-- "1" Settings
    State "1" *-- "0..*" ContainerRecord
    State "1" *-- "0..*" AppRecord
    ContainerRecord "1" o-- "0..*" AppRecord : contient

    note for AppRecord "Aucun fichier .deb n'est conservé après l'installation. La version est comparée avec les règles de version Debian."
    note for AppRecord "data_candidate_paths sert à proposer la suppression des données à la désinstallation. Rien n'est supprimé sans accord de l'utilisateur."
```

## Installation d'un `.deb`

Source : [`current/sequence-install.mmd`](current/sequence-install.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Sélectionne un fichier .deb
    UI->>UI: Copie le fichier depuis le portail vers le dossier de travail
    UI->>CORE: Demande l'installation du fichier copié
    CORE->>HOST: Prépare le conteneur principal
    HOST->>DBX: distrobox create ou démarrage si nécessaire
    DBX-->>HOST: Conteneur prêt
    HOST-->>CORE: Conteneur prêt
    CORE->>HOST: Lit les métadonnées du .deb
    HOST->>DBX: distrobox enter deblauncher -- dpkg-deb -f ...
    DBX-->>HOST: Nom du paquet, version, architecture
    HOST-->>CORE: Métadonnées

    alt Paquet déjà suivi avec une version plus récente
        CORE-->>UI: Propose la mise à jour
        Note over CORE,UI: Voir sequence-update.mmd
    else Paquet déjà suivi avec une version égale ou plus ancienne
        CORE-->>UI: Refuse avec un message clair
    else Nouveau paquet
        CORE->>HOST: Simule l'installation dans le conteneur principal
        HOST->>DBX: distrobox enter deblauncher -- apt-get --simulate install ./paquet.deb
        DBX-->>HOST: Résultat de la simulation
        HOST-->>CORE: Résultat
        alt Simulation réussie
            CORE->>HOST: Installe le paquet
            HOST->>DBX: apt-get install ./paquet.deb
            HOST->>DBX: apt-mark manual paquet et nettoyage du cache APT
            CORE->>HOST: Intègre l'application au menu
            HOST->>MENU: Crée le lanceur, le fichier .desktop et l'icône
            CORE->>CORE: Enregistre l'application dans l'état local
            CORE->>HOST: Supprime le .deb temporaire
            CORE-->>UI: Installation réussie
        else Conflit détecté
            CORE->>CORE: Applique la stratégie de conflit entre conteneurs
            Note over CORE,HOST: Voir activity-conflict.mmd
            CORE-->>UI: Résultat ou erreur explicite
        end
    end

    CORE->>HOST: Demande l'arrêt différé si aucune application ne tourne
```

## Mise à jour par un `.deb` plus récent

Source : [`current/sequence-update.mmd`](current/sequence-update.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox

    U->>UI: Fournit un nouveau fichier .deb
    UI->>UI: Copie le fichier dans le dossier de travail
    UI->>CORE: Demande la mise à jour
    CORE->>HOST: Lit le nom du paquet et la version
    HOST->>DBX: distrobox enter <conteneur> -- dpkg-deb -f ...
    DBX-->>HOST: Nom du paquet, version, architecture
    HOST-->>CORE: Métadonnées
    CORE->>CORE: Compare la version avec la version installée

    alt Version plus récente
        CORE-->>UI: Affiche la confirmation de mise à jour
        U->>UI: Confirme
        UI->>CORE: Confirme la mise à jour
        CORE->>HOST: Démarre le conteneur de l'application si besoin
        HOST->>DBX: distrobox enter <conteneur> -- vérification d'APT
        CORE->>HOST: Simule puis installe le nouveau .deb
        HOST->>DBX: apt-get --simulate install ./nouveau.deb
        HOST->>DBX: apt-get install ./nouveau.deb
        HOST->>DBX: apt-mark manual paquet et nettoyage du cache APT
        alt Installation réussie
            CORE->>HOST: Met à jour le lanceur, le .desktop et l'icône
            CORE->>CORE: Met à jour la version dans l'état local
            CORE->>HOST: Supprime le .deb temporaire
            CORE-->>UI: Mise à jour terminée
            Note over CORE,UI: Les données de l'application sont conservées.
        else Échec de l'installation
            CORE-->>UI: Affiche l'erreur et garde l'ancienne version
        end
    else Version égale ou plus ancienne
        CORE-->>UI: Refuse la mise à jour et explique pourquoi
    else Paquet non installé
        CORE-->>UI: Propose l'installation normale
        Note over CORE,UI: Voir sequence-install.mmd
    end

    CORE->>HOST: Demande l'arrêt différé si aucune application ne tourne
```

## Désinstallation et choix des données

Source : [`current/sequence-uninstall.mmd`](current/sequence-uninstall.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
sequenceDiagram
    actor U as Utilisateur
    participant UI as Interface
    participant CORE as Cœur DebLauncher
    participant HOST as Assistant hôte
    participant DBX as Distrobox
    participant MENU as Menu des applications

    U->>UI: Choisit une application et demande la désinstallation
    UI->>CORE: Demande la désinstallation
    CORE->>CORE: Prépare la liste des dossiers de données possibles
    CORE-->>UI: Affiche la confirmation et l'option de suppression des données
    U->>UI: Confirme la désinstallation et choisit ou non de supprimer les données
    UI->>CORE: Transmet le choix

    CORE->>HOST: Démarre le conteneur de l'application si besoin
    HOST->>DBX: distrobox enter <conteneur> -- vérification d'APT
    CORE->>HOST: Désinstalle le paquet
    HOST->>DBX: apt-get remove --purge <paquet>
    HOST->>DBX: apt-get autoremove --purge
    HOST->>DBX: nettoie le cache APT

    CORE->>HOST: Retire l'intégration au menu
    HOST->>MENU: Supprime le lanceur, le .desktop et l'icône
    CORE->>CORE: Retire l'application de l'état local

    alt Suppression des données demandée
        CORE->>CORE: Vérifie que chaque chemin est dans un dossier XDG autorisé
        CORE->>HOST: Supprime uniquement les dossiers de données confirmés
        CORE-->>UI: Désinstallation terminée avec suppression des données
    else Données à conserver
        CORE-->>UI: Désinstallation terminée, données conservées
    end

    alt Conteneur de secours devenu vide
        CORE->>HOST: Arrête et détruit le conteneur de secours
        HOST->>DBX: distrobox stop puis distrobox rm
    else Conteneur principal ou conteneur encore utilisé
        CORE->>HOST: Demande l'arrêt différé si aucune application ne tourne
    end
```

## Démarrage et arrêt d'un conteneur

Source : [`current/sequence-launch-stop.mmd`](current/sequence-launch-stop.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
sequenceDiagram
    actor U as Utilisateur
    participant MENU as Menu des applications
    participant RUN as Lanceur deblauncher-run
    participant LOCK as Références et minuterie
    participant DBX as Distrobox
    participant APP as Application dans le conteneur

    U->>MENU: Clique sur une application installée
    MENU->>RUN: Lance deblauncher-run <application>
    RUN->>LOCK: Ajoute une référence pour le conteneur
    alt Conteneur arrêté
        RUN->>DBX: Démarre le conteneur si besoin
        DBX-->>RUN: Conteneur prêt
    end
    RUN->>APP: Lance l'application avec distrobox enter
    Note over LOCK: La minuterie d'inactivité est annulée.

    U->>APP: Utilise l'application
    APP-->>RUN: L'application se termine
    RUN->>LOCK: Retire la référence du conteneur

    alt D'autres applications tournent encore dans le conteneur
        LOCK->>LOCK: Ne rien arrêter
    else Plus aucune application ni opération en cours
        LOCK->>LOCK: Démarre la minuterie d'inactivité
        Note over LOCK: Un lancement pendant la minuterie l'annule.
        LOCK->>DBX: À la fin de la minuterie, arrête le conteneur
        DBX-->>LOCK: Conteneur arrêté
    end
```

## Choix du conteneur en cas de conflit

Source : [`current/activity-conflict.mmd`](current/activity-conflict.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
flowchart TD
    start["Demande d'installation d'un .deb"] --> meta["Lire le nom du paquet et la version"]
    meta --> testMain["Tester l'installation dans le conteneur principal<br/>apt-get --simulate"]
    testMain --> okMain{"Simulation réussie ?"}
    okMain -->|Oui| installMain["Installer dans le conteneur principal"]
    okMain -->|Non| scan["Tester successivement les conteneurs de secours existants"]
    scan --> okOther{"Un conteneur accepte l'installation ?"}
    okOther -->|Oui| installOther["Installer dans ce conteneur de secours"]
    okOther -->|Non| create["Créer un nouveau conteneur deblauncher-N"]
    create --> testNew["Tester l'installation dans le nouveau conteneur"]
    testNew --> okNew{"Simulation réussie ?"}
    okNew -->|Oui| installNew["Installer dans le nouveau conteneur"]
    okNew -->|Non| destroy["Détruire immédiatement le nouveau conteneur"]
    destroy --> error["Afficher l'erreur et ne rien installer"]
    installMain --> save["Enregistrer l'application et son conteneur"]
    installOther --> save
    installNew --> save
    save --> idle["Programmer l'arrêt du conteneur si inactif"]

    uninstall["Désinstallation d'une application"] --> empty{"Conteneur de secours vide ?"}
    empty -->|Oui| remove["Arrêter et détruire le conteneur"]
    empty -->|Non| keep["Conserver le conteneur pour les autres applications"]
```

## États d'un conteneur

Source : [`current/states-container.mmd`](current/states-container.mmd)

```mermaid
%% Fichier réalisé avec une assistance IA.
stateDiagram-v2
    state "Absent" as Absent
    state "Création en cours" as Creating
    state "Démarrage en cours" as Starting
    state "En marche, inactif" as Idle
    state "En marche, utilisé" as Busy
    state "Arrêt en cours" as Stopping
    state "Arrêté" as Stopped
    state "Suppression en cours" as Removing

    [*] --> Absent
    Absent --> Creating: Première utilisation
    Creating --> Starting: Conteneur créé
    Creating --> Absent: Échec de création, nettoyage
    Absent --> Starting: Conteneur existant à démarrer
    Starting --> Idle: Démarrage terminé
    Starting --> Stopped: Échec du démarrage, erreur signalée
    Stopped --> Starting: Installation, mise à jour, désinstallation ou lancement
    Idle --> Busy: Application lancée ou opération APT en cours
    Busy --> Idle: Dernière application terminée ou opération finie
    Idle --> Stopping: Fin de la minuterie d'inactivité ou arrêt demandé
    Stopping --> Stopped: Arrêt confirmé
    Stopped --> Removing: Conteneur de secours vide ou suppression demandée
    Removing --> Absent: Conteneur supprimé

    note right of Idle
        Aucun conteneur ne démarre à l'ouverture de la session.
        La minuterie est annulée si une application démarre.
    end note
```
