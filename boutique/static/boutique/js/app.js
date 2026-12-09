// Petits scripts du site Darna Miel (le site fonctionne aussi sans JavaScript).
document.addEventListener("DOMContentLoaded", function () {
  // 1. Menu « hamburger » sur téléphone
  var bouton = document.querySelector(".menu-bouton");
  var menu = document.getElementById("menu");
  if (bouton && menu) {
    bouton.addEventListener("click", function () {
      var ouvert = menu.classList.toggle("ouvert");
      bouton.setAttribute("aria-expanded", ouvert ? "true" : "false");
    });
  }

  // 2. Anti double clic : un formulaire marqué data-un-seul-envoi ne part qu'une fois.
  //    (Le serveur protège AUSSI avec une clé unique : le JavaScript n'est qu'un confort.)
  document.querySelectorAll("form[data-un-seul-envoi]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (f.dataset.envoye) { e.preventDefault(); return; }
      f.dataset.envoye = "1";
      f.querySelectorAll("button[type=submit]").forEach(function (b) {
        b.disabled = true;
        b.textContent = "Envoi en cours…";
      });
    });
  });

  // 3. Page commande : recalcul du total quand on change de zone de livraison.
  var donnees = document.getElementById("totaux-zones");
  var choixZone = document.getElementById("id_zone");
  if (donnees && choixZone) {
    var totaux = JSON.parse(donnees.textContent);
    var maj = function () {
      var t = totaux.find(function (x) { return String(x.id) === choixZone.value; });
      if (!t) return;
      document.getElementById("frais-livraison").textContent = t.frais;
      document.getElementById("total-ht").textContent = t.ht;
      document.getElementById("total-tva").textContent = t.tva;
      document.getElementById("total-ttc").textContent = t.ttc;
      var msg = document.getElementById("cod-refus");
      msg.textContent = t.cod_refus;
      msg.hidden = !t.cod_refus;
    };
    choixZone.addEventListener("change", maj);
    maj();
  }

  // 4. Cartes produit : quand on choisit un format (250 g, 500 g, 1 kg),
  //    on met à jour le prix, l'image, le lien et le badge de stock.
  document.querySelectorAll("[data-carte]").forEach(function (carte) {
    carte.querySelectorAll("input[name=variante]").forEach(function (choix) {
      choix.addEventListener("change", function () {
        var d = choix.dataset, dispo = parseInt(d.dispo, 10);
        carte.querySelector("[data-prix]").textContent = d.prix;
        carte.querySelector("[data-image]").src = d.image;
        carte.querySelectorAll("[data-lien]").forEach(function (a) { a.href = d.lien; });
        var badge = carte.querySelector("[data-badge]");
        badge.hidden = dispo > 5;
        badge.textContent = dispo <= 0 ? "Épuisé" : "Plus que " + dispo + " !";
        var bouton = carte.querySelector("[data-bouton]");
        bouton.disabled = dispo <= 0;
        bouton.textContent = dispo <= 0 ? "Épuisé" : "Ajouter au panier";
      });
    });
  });

  // 5. Bandeau cookies : affiché tant que le visiteur n'a pas cliqué « J'ai compris ».
  var bandeau = document.getElementById("bandeau-cookies");
  if (bandeau) {
    var dejaVu = false;
    try { dejaVu = localStorage.getItem("darna-cookies") === "ok"; } catch (e) {}
    bandeau.hidden = dejaVu;
    document.getElementById("cookies-ok").addEventListener("click", function () {
      try { localStorage.setItem("darna-cookies", "ok"); } catch (e) {}
      bandeau.hidden = true;
    });
  }

  // 6. Fiche produit : boutons − et + autour de la quantité.
  document.querySelectorAll("[data-quantite]").forEach(function (bloc) {
    var champ = bloc.querySelector("input");
    var changer = function (pas) {
      var min = parseInt(champ.min || "1", 10), max = parseInt(champ.max || "999", 10);
      var v = (parseInt(champ.value, 10) || min) + pas;
      champ.value = Math.min(max, Math.max(min, v));
    };
    bloc.querySelector("[data-moins]").addEventListener("click", function () { changer(-1); });
    bloc.querySelector("[data-plus]").addEventListener("click", function () { changer(1); });
  });
});
