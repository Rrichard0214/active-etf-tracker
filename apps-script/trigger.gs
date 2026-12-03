// 主動式 ETF：用 Google Apps Script 準時叫 GitHub 開始抓資料（GitHub 免費排程常被跳過）。
// 權杖放在「專案設定 → 指令碼屬性」的 GITHUB_TOKEN，不要寫進程式碼。

const REPO = 'Rrichard0214/active-etf-tracker';
const WORKFLOW = 'update.yml';

// 台灣時間要觸發的小時：週一至五 16、17、18、20、21、23 點；週二至六 2、7 點（與 GitHub 備援排程相同）
const EVENING_HOURS = [16, 17, 18, 20, 21, 23]; // 週一(1)～週五(5)
const MORNING_HOURS = [2, 7];           // 週二(2)～週六(6)

// 每小時執行一次，時間到才觸發
function tick() {
  const now = new Date();
  const hour = Number(Utilities.formatDate(now, 'Asia/Taipei', 'H'));
  const day = Number(Utilities.formatDate(now, 'Asia/Taipei', 'u')); // 1=週一 … 7=週日
  const evening = day >= 1 && day <= 5 && EVENING_HOURS.includes(hour);
  const morning = day >= 2 && day <= 6 && MORNING_HOURS.includes(hour);
  if (evening || morning) dispatch(true);
}

// 呼叫 GitHub 手動執行 update.yml；save=true 會存檔並發布網站
function dispatch(save) {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('請先在指令碼屬性設定 GITHUB_TOKEN');
  const res = UrlFetchApp.fetch(
    `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + token,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
      },
      payload: JSON.stringify({ ref: 'main', inputs: { save: save } }),
      muteHttpExceptions: true,
    }
  );
  const code = res.getResponseCode();
  if (code !== 204) throw new Error('GitHub 回應 ' + code + '：' + res.getContentText());
  console.log('已觸發 update.yml，save=' + save);
}

// 試抓一次、不存檔，用來確認權杖可用
function testDispatch() {
  dispatch(false);
}

// 執行一次即可：建立每小時觸發器（重複執行不會重複建立）
function setup() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'tick')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('tick').timeBased().everyHours(1).create();
  console.log('已建立每小時觸發器');
}
