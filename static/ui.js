document.querySelectorAll('[data-confirm]').forEach(button => {
  button.addEventListener('click', event => {
    if (!window.confirm(button.dataset.confirm)) event.preventDefault()
  })
})
document.querySelector('[data-back]')?.addEventListener('click', () => history.back())
document.querySelector('[data-shelf]')?.addEventListener('submit', event => {
  const form = event.currentTarget
  form.action = '/shelves/' + form.querySelector('select').value
})
