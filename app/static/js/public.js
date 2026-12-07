"use strict";

const PUBLIC_TRANSLATIONS = {
  ru: {
    "meta.title":"Qosyu — Умный сбор вторсырья в Атырау",
    "meta.description":"Заявки на вывоз вторсырья на карте, маршруты для переработчиков и чат для договорённостей в Атырау. Присоединяйся к локальному проекту.",
    "pilot.title":"Оставить заявку на пилот", "pilot.company":"Название заведения", "pilot.contact":"Контакт для связи", "pilot.comment":"Комментарий",
    "pilot.privacy":"Отправляя форму, вы передаёте эти данные для рассмотрения заявки и обратной связи. Подробнее:",
    "pilot.send":"Отправить заявку", "pilot.success":"Заявка сохранена. Спасибо за интерес к пилоту!",
    "pilot.error":"Не удалось сохранить заявку. Проверьте поля и попробуйте ещё раз.", "pilot.rateLimit":"Слишком много заявок. Повторите попытку через час.",
    "contacts.title":"Контакты",
    "demo.business":"Войти как тестовый бизнес", "demo.recycler":"Войти как переработчик",
    "demo.businessName":"Демо · бизнес", "demo.recyclerName":"Демо · переработчик", "demo.point":"Демо-точка",
    "demo.hint":"Быстрый демо-вход без регистрации. Вымышленные данные хранятся только в памяти вкладки и сбрасываются при её перезагрузке.",
    "demo.notice":"Демо-режим: тестовые данные, без реального вывоза. Маршрут на карте — условная схема, не дорожная навигация.",
    "demo.unavailable":"Это действие доступно в рабочем аккаунте. В демо можно создать заявку, принять зону и отметить её завершение.",
    "demo.ai":"В демо внешние ИИ-запросы отключены. Gemini работает с доступными данными после обычного входа.",
    "demo.zoneCount":"Создано демо-зон",
  },
  en: {
    "meta.title":"Qosyu — Smart recyclables collection in Atyrau",
    "meta.description":"Recyclable pickup requests on a map, routes for recyclers and a chat to agree collections in Atyrau. Join the local project.",
    "pilot.title":"Apply for the pilot", "pilot.company":"Establishment name", "pilot.contact":"Contact details", "pilot.comment":"Comment",
    "pilot.privacy":"Submitting this form shares these details for reviewing your enquiry and responding. Learn more:",
    "pilot.send":"Send enquiry", "pilot.success":"Your enquiry has been saved. Thank you for your interest!",
    "pilot.error":"Your enquiry could not be saved. Check the fields and try again.", "pilot.rateLimit":"Too many enquiries. Please try again in an hour.",
    "contacts.title":"Contacts",
    "demo.business":"Enter as a test business", "demo.recycler":"Enter as a recycler",
    "demo.businessName":"Demo · business", "demo.recyclerName":"Demo · recycler", "demo.point":"Demo stop",
    "demo.hint":"Quick demo access without registration. Fictional data stay in tab memory and reset when the tab reloads.",
    "demo.notice":"Demo mode: test data, no physical collection. The map route is a schematic, not road navigation.",
    "demo.unavailable":"This action requires a regular account. The demo lets you create requests, accept a zone and mark it complete.",
    "demo.ai":"External AI requests are disabled in the demo. Gemini can access permitted data after regular sign-in.",
    "demo.zoneCount":"Demo zones created",
  },
  kk: {
    "meta.title":"Qosyu — Атыраудағы қайталама шикізатты ақылды жинау",
    "meta.description":"Атыраудағы қайталама шикізатты алып кету өтінімдері картада, өңдеушілерге арналған бағыттар және келісуге арналған чат. Жергілікті жобаға қосыл.",
    "pilot.title":"Пилотқа өтінім беру", "pilot.company":"Мекеме атауы", "pilot.contact":"Байланыс дерегі", "pilot.comment":"Түсініктеме",
    "pilot.privacy":"Форманы жіберу арқылы деректерді өтінімді қарау және кері байланыс үшін бересіз. Толығырақ:",
    "pilot.send":"Өтінімді жіберу", "pilot.success":"Өтінім сақталды. Қызығушылығыңызға рақмет!",
    "pilot.error":"Өтінім сақталмады. Өрістерді тексеріп, қайталап көріңіз.", "pilot.rateLimit":"Өтінім тым көп. Бір сағаттан кейін қайталап көріңіз.",
    "contacts.title":"Байланыс",
    "demo.business":"Сынақ бизнесі ретінде кіру", "demo.recycler":"Өңдеуші ретінде кіру",
    "demo.businessName":"Демо · бизнес", "demo.recyclerName":"Демо · өңдеуші", "demo.point":"Демо-нүкте",
    "demo.hint":"Тіркелусіз жылдам демо-кіру. Ойдан шығарылған деректер қойынды жадында сақталады және қайта жүктегенде өшеді.",
    "demo.notice":"Демо-режим: сынақ деректері, нақты тасымалдау жоқ. Картадағы бағыт — шартты сызба, жол навигациясы емес.",
    "demo.unavailable":"Бұл әрекетке жұмыс тіркелгісі қажет. Демода өтінім жасап, аймақты қабылдап, аяқталғанын белгілеуге болады.",
    "demo.ai":"Демода сыртқы ЖИ сұраулары өшірілген. Gemini қалыпты кіруден кейін рұқсат етілген деректермен жұмыс істейді.",
    "demo.zoneCount":"Жасалған демо-аймақтар",
  },
};
for(const lang of SUPPORTED_LANGS) Object.assign(TRANSLATIONS[lang],PUBLIC_TRANSLATIONS[lang]);

function updatePublicMetadata() {
  const locationAttribute = `data-contact-location-${getLang()}`;
  document.querySelectorAll(`[${locationAttribute}]`).forEach(element => {
    element.textContent = element.getAttribute(locationAttribute);
  });
  document.title=t("meta.title");
  document.querySelector('meta[name="description"]').content=t("meta.description");
  for(const [key,value] of Object.entries({title:t("meta.title"),description:t("meta.description"),
    locale:{ru:"ru_RU",en:"en_US",kk:"kk_KZ"}[getLang()]})) {
    const tag=document.querySelector(`meta[property="og:${key}"]`);
    if(tag) tag.content=value;
  }
  const url=new URL(location.href);
  if(getLang()==="ru") url.searchParams.delete("lang");else url.searchParams.set("lang",getLang());
  const canonical=`https://qosyu.com/${getLang()==="ru"?"":`?lang=${getLang()}`}`;
  document.querySelector('link[rel="canonical"]').href=canonical;
  document.querySelector('meta[property="og:url"]').content=canonical;
  history.replaceState(null,"",url);
  for(const kind of ["privacy","terms"]) document.getElementById(`${kind}Link`).href=`/${kind}?lang=${getLang()}`;
}

function openPilotModal() {
  openModal(`<h3>${esc(t("pilot.title"))}</h3><form id="pilotForm">
    <label for="pilotCompany">${esc(t("pilot.company"))}</label>
    <input class="field" id="pilotCompany" name="company_name" required minlength="2" maxlength="120" autocomplete="organization" />
    <label for="pilotContact">${esc(t("pilot.contact"))}</label>
    <input class="field" id="pilotContact" name="contact" required minlength="3" maxlength="160" />
    <label for="pilotComment">${esc(t("pilot.comment"))}</label>
    <textarea class="field" id="pilotComment" name="comment" maxlength="2000" rows="3"></textarea>
    <p class="meta">${esc(t("pilot.privacy"))} <a href="/privacy?lang=${getLang()}" target="_blank" rel="noopener">${esc(t("footer.privacy"))}</a></p>
    <label class="consent-check"><input type="checkbox" id="pilotConsent" required /><span>${esc(t("consent.label"))}</span></label>
    <p class="form-error" id="pilotError" role="alert"></p>
    <button class="btn btn-wine" type="submit">${esc(t("pilot.send"))}</button></form>`);
  document.getElementById("pilotForm").addEventListener("submit",async e=>{
    e.preventDefault();
    const button=e.currentTarget.querySelector('button[type="submit"]'), error=document.getElementById("pilotError");
    button.disabled=true;error.textContent="";
    try {
      await api("/public/pilot","POST",{company_name:document.getElementById("pilotCompany").value.trim(),
        contact:document.getElementById("pilotContact").value.trim(),comment:document.getElementById("pilotComment").value.trim(),language:getLang(),
        consent:document.getElementById("pilotConsent").checked});
      openModal(`<h3>${esc(t("pilot.title"))}</h3><p role="status">${esc(t("pilot.success"))}</p>`);
    } catch(err) {
      error.textContent=err.status===429?t("pilot.rateLimit"):t("pilot.error");
    } finally {button.disabled=false;}
  });
}

function demoButtons() {
  return `<div class="demo-options"><p class="meta">${esc(t("demo.hint"))}</p>
    <button class="btn btn-outline" type="button" data-demo="sme">${esc(t("demo.business"))}</button>
    <button class="btn btn-outline" type="button" data-demo="recycler">${esc(t("demo.recycler"))}</button></div>`;
}

function bindDemoButtons() {
  modalContent.querySelectorAll("[data-demo]").forEach(button=>button.addEventListener("click",()=>{
    const role=button.dataset.demo;
    if(!["sme","recycler"].includes(role)) return;
    setSession(null,QosyuDemo.user(role));state.demo=role;
    document.getElementById("demoNotice").classList.remove("hidden");
    closeModal();showCabinet();toast(t("demo.notice"));
  }));
}
