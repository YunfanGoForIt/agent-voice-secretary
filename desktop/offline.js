const retry = document.getElementById('retry');
const result = document.getElementById('result');
retry.addEventListener('click', async () => {
  retry.disabled = true;
  result.textContent = '正在重新连接…';
  const connected = await window.secretaryDesktop.openConsole();
  result.textContent = connected ? '已连接，正在打开控制台…' : '仍未连接，请检查 Python 环境和本地服务日志。';
  retry.disabled = false;
});
