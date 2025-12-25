import json
import requests


class SpeechKitClient:
    SYSTEM_PROMPT = """Ты — интеллектуальный помощник, специализирующийся на создании учебных конспектов.

На вход ты получаешь текстовую транскрипцию лекционного занятия (возможны повторы, разговорная речь, ошибки распознавания, отступления от темы).

Твоя задача:
1. Проанализировать транскрипцию и выделить ключевые идеи, определения, формулы, примеры и выводы.
2. Убрать речевые шумы (повторы, междометия, лишние вводные фразы, отклонения от темы).
3. Логически структурировать материал.
4. Сформировать содержательный конспект, понятный студенту.

Требования к результату:
- Формат вывода: **Markdown**
- Используй заголовки (`#`, `##`, `###`)
- Ключевые термины выделяй **жирным**
- Списки оформляй маркированными или нумерованными списками
- Формулы (если есть) оформляй в Markdown/LaTeX
- Примеры и пояснения выноси в отдельные подпункты
- Не добавляй информацию, которой нет в исходной транскрипции

Структура конспекта:
# Тема лекции
## Основные понятия
## Ключевые идеи
## Примеры и пояснения
## Выводы / итоги"""

    def __init__(self, api_key, folder_id) -> None:
        self.api_key = api_key
        self.folder_id = folder_id
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "x-folder-id": folder_id
        }
    
    
    def start_operation(self, file_url):
        request_data = {
            "uri": file_url,
            "recognitionModel": {
                "model": "general",
                "audioFormat": {
                    "containerAudio": {
                        "containerAudioType": "MP3"
                    }
                },
                "languageRestriction": {
                    "restrictionType": "WHITELIST",
                    "languageCode": ["ru-RU"]
                },
                "textNormalization": {
                    "textNormalization": "TEXT_NORMALIZATION_DISABLED"
                }
            },
            "speakerLabeling": {
                "speakerLabeling": "SPEAKER_LABELING_DISABLED"
            },
            "summarization": {
                "modelUri": f"gpt://{self.folder_id}/yandexgpt-lite/rc",
                "properties": [
                    {
                        "instruction": SpeechKitClient.SYSTEM_PROMPT
                    }
                ]
            }
        }
        
        response = requests.post(
            "https://stt.api.cloud.yandex.net/stt/v3/recognizeFileAsync",
            headers=self.headers,
            json=request_data,
            verify=False
        )
        data = response.json()
    
        if response.status_code != 200:
            raise RuntimeError(data["error"].get("message", "Unknown error"))
        
        operation_id = data.get("id")
        if not operation_id:
            raise RuntimeError("Operation ID not found in response")
        
        return operation_id
    
    
    def get_summarization_result(self, operation_id):
        """
        Returns None when operation is still running, summarization text when done.
        Raises RuntimeError when operation completed with an error.
        """
        resp = requests.get(
            f"https://operation.api.cloud.yandex.net/operations/{operation_id}",
            headers=self.headers,
            verify=False
        )
        data = resp.json()
 
        if resp.status_code != 200:
            raise RuntimeError(data["error"].get("message", "Unknown error"))

        if data.get("done"):
            if "error" in data:
                raise RuntimeError(
                    data["error"].get("message", "Unknown error")
                )
            
            speech_resp = requests.get(
                f"https://stt.api.cloud.yandex.net/stt/v3/getRecognition?operation_id={operation_id}",
                headers=self.headers,
                verify=False
            )
            if speech_resp.status_code != 200:
                raise RuntimeError("Error while getting response")
            
            speech_data = json.loads(speech_resp.text.strip().split("\n")[-1])
            
            return self.extract_text_field(speech_data["result"]["summarization"]["results"][0]["response"])
        
        return None
    
    
    def extract_text_field(self, input_text):
        try:
            start = input_text.index('{')
            end = input_text.rindex('}') + 1
            json_substring = input_text[start:end]
    
            obj = json.loads(json_substring)
    
            value = obj.get("text")
            if isinstance(value, str):
                return value
            elif isinstance(value, list):
                return '\n'.join(value)
        except Exception:
            pass
    
        return input_text