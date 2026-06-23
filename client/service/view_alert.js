const modal = document.getElementById('alert_view');
const closeModalButton = document.getElementById('close_modal');
const modalOkButton = document.getElementById('modal_ok_button');
const modalMessage = document.getElementById('modal_message');

function showMessage(message) {
    modalMessage.textContent = message;
    modal.classList.remove('hidden'); 
}

function hideMessage() {
    modal.classList.add('hidden'); 
}

closeModalButton.addEventListener('click', hideMessage);
modalOkButton.addEventListener('click', hideMessage);
