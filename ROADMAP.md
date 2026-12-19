<!-- Fichier réalisé avec une assistance IA. -->

# Feuille de route de DebLauncher

Évolutions prévues, pas encore commencées.

## Logiciels livrés en plusieurs `.deb`

Aujourd'hui, DebLauncher installe un seul `.deb` à la fois. Certains logiciels sont livrés en plusieurs paquets, par exemple LibreOffice officiel (un `.deb` par module : Writer, Calc, Impress…). Ils ne peuvent donc pas être installés en une fois.

Piste : accepter plusieurs `.deb` d'un même logiciel dans une seule opération, avec une simulation APT commune, une seule confirmation et un seul conteneur.

## Actions du clic droit dans le menu

Les actions du clic droit fournies par un paquet (par exemple « Nouvelle fenêtre ») sont retirées des entrées de menu, car leur commande se lançait sur l'hôte, où le programme n'existe pas.

Piste : envelopper la commande de chaque action par `deblauncher-run`, comme la commande principale, et mettre aussi à jour ces actions lors de la réparation du lanceur.
