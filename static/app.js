// Ждем полной загрузки страницы
window.addEventListener('load', function() {
  initForm();
});

// Также пробуем инициализировать сразу, если DOM уже готов
if (document.readyState === 'complete' || document.readyState === 'interactive') {
  setTimeout(initForm, 100);
}

function initForm() {
  const form = document.getElementById("passengerForm");
  const resultBox = document.getElementById("result");
  const transportSelect = document.querySelector('select[name="transport_type"]');
  const managerIdInput = document.getElementById("managerId");
  const submitBtn = document.getElementById("submitBtn");
  const tg = window.Telegram?.WebApp;

  if (!form || !resultBox || !submitBtn) {
    // Если элементы не найдены, пробуем еще раз
    setTimeout(initForm, 200);
    return;
  }

  function showResult(message, isError = false) {
    if (resultBox) {
      resultBox.textContent = message;
      resultBox.classList.toggle("error", isError);
      resultBox.hidden = false;
    }
  }

  function toggleTransportFields() {
    if (!transportSelect) return;
    const value = transportSelect.value;
    document.querySelectorAll("[data-transport]").forEach((input) => {
      const isPlaneField = input.dataset.transport === "plane";
      const isTrainField = input.dataset.transport === "train";
      const shouldShow =
        (value === "plane" && isPlaneField) || (value === "train" && isTrainField);

      const label = input.closest("label");
      if (label) {
        label.classList.toggle("hidden", !shouldShow);
      }
      input.required = shouldShow;
    });
  }

  function initTelegramUser() {
    if (!managerIdInput) return;
    if (!tg) {
      return;
    }
    tg.ready();
    const user = tg.initDataUnsafe?.user;
    if (user?.id) {
      managerIdInput.value = user.id;
    }
  }

  async function submitPassenger() {
    if (!form || !submitBtn) return;
    
    const formData = new FormData(form);
    
    // Проверяем, что manager_id заполнен
    if (!formData.get("manager_telegram_id")) {
      showResult("❌ Ошибка: не удалось определить менеджера. Откройте приложение через Telegram.", true);
      return;
    }

    // Показываем индикатор загрузки
    submitBtn.disabled = true;
    const originalText = submitBtn.textContent;
    submitBtn.textContent = "Отправка...";
    
    try {
      const response = await fetch("/api/passengers/", {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail ?? "Не удалось сохранить пассажира");
      }

      const data = await response.json();
      showResult(`✅ Пассажир создан (ID: ${data.id})`);
      form.reset();
      toggleTransportFields();
      initTelegramUser(); // Восстанавливаем manager_id после reset
    } catch (error) {
      showResult(`❌ Ошибка: ${error.message}`, true);
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = originalText;
    }
  }

  // Блокируем стандартную отправку формы
  form.onsubmit = function(e) {
    e.preventDefault();
    e.stopPropagation();
    submitPassenger();
    return false;
  };
  
  // Навешиваем обработчик на кнопку
  submitBtn.onclick = function() {
    submitPassenger();
  };
  
  // Инициализация
  if (transportSelect) {
    transportSelect.addEventListener("change", toggleTransportFields);
    toggleTransportFields();
  }
  initTelegramUser();
  
  // Показываем, что скрипт загружен (для отладки)
  showResult("✅ Форма готова к использованию", false);
  setTimeout(function() {
    if (resultBox && resultBox.textContent === "✅ Форма готова к использованию") {
      resultBox.hidden = true;
    }
  }, 2000);
}
