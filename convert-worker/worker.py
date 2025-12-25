import json
import os
import subprocess
import boto3
import logging
import io
from markdown_pdf import MarkdownPdf, Section
from fastapi import FastAPI, Request, Response

from speechkit import SpeechKitClient


logger = logging.getLogger()
logger.setLevel(logging.INFO)

yc_sa_access_key = os.environ["YC_SA_ACCESS_KEY"]
yc_sa_secret_key = os.environ["YC_SA_SECRET_KEY"]
yc_sa_api_key = os.environ["YC_SA_API_KEY"]
yc_folder_id = os.environ["YC_FOLDER_ID"]
yc_zone = os.environ["YC_ZONE"]
yc_bucket = os.environ["YC_BUCKET"]
yc_ymq_url = os.environ["YC_YMQ_URL"]
yc_ydb_docapi_url = os.environ["YC_YDB_DOCAPI_URL"]
tasks_table_name = os.environ["TASKS_TABLE_NAME"]
PORT = int(os.environ["PORT"])
TEMP_DIR = "/tmp"

speechkit_client = SpeechKitClient(yc_sa_api_key, yc_folder_id)
boto_session = boto3.Session(
    aws_access_key_id=yc_sa_access_key,
    aws_secret_access_key=yc_sa_secret_key
)
storage_client = boto_session.client(
    service_name="s3",
    endpoint_url="https://storage.yandexcloud.net",
    region_name=yc_zone,
)
tasks_table = boto_session.resource(
    service_name="dynamodb",
    endpoint_url=yc_ydb_docapi_url,
    region_name=yc_zone,
).Table(tasks_table_name)
sqs_client = boto_session.client(
    service_name="sqs",
    endpoint_url="https://message-queue.api.cloud.yandex.net",
    region_name=yc_zone,
)


def convert(video_url, output_path):
    command = [
        'ffmpeg',
        '-i', video_url,
        '-vn',
        '-ac', '1',
        '-ar', '48000',
        '-c:a', 'libmp3lame',
        '-q:a', '4',
        '-y',
        output_path
    ]
    
    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError:
        logger.exception("ffmpeg error")
        raise


def check_status(task_id, operation_id):
    try:
        summary = speechkit_client.get_summarization_result(operation_id)
    except Exception as e:
        logger.exception("Speechkit error")
        tasks_table.update_item(
            Key={"id": task_id},
            AttributeUpdates={
                "status": {"Value": "error", "Action": "PUT"},
                "error": {"Value": ' '.join(e.args), "Action": "PUT"}
            },
        )
        return
    
    if not summary:
        sqs_client.send_message(
            QueueUrl=yc_ymq_url,
            MessageBody=json.dumps({
                "task_id": task_id,
                "operation_id": operation_id,
                "is_processing": True,
            }),
            DelaySeconds=30,
        )
        return
    
    pdf = MarkdownPdf(toc_level=2, optimize=True)
    pdf.add_section(Section(summary))
    bytes_buffer = io.BytesIO()
    pdf.save_bytes(bytesio=bytes_buffer)
    doc_data = bytes_buffer.getvalue()
    
    storage_client.put_object(
        Bucket=yc_bucket,
        Key=task_id,
        Body=doc_data,
        ContentType="application/pdf",
        ContentDisposition='attachment; filename="summary.pdf"'
    )
    
    tasks_table.update_item(
        Key={"id": task_id},
        AttributeUpdates={
            "status": {"Value": "done", "Action": "PUT"}
        },
    )
    logger.info(f"Task {task_id} is done")


def process_message(body):
    task_id = body.get("task_id")
    is_processing = body.get("is_processing")

    if not task_id:
        logger.warning("Invalid message body: %s", body)
        return

    if not is_processing:
        direct_url = body.get("direct_url")
        
        if not direct_url:
            logger.warning("Invalid message body: %s", body)
            return

        tasks_table.update_item(
            Key={"id": task_id},
            AttributeUpdates={
                "status": {"Value": "processing", "Action": "PUT"},
            },
        )
    
        temp_audio_filename = f"{task_id}.mp3"
        temp_path = os.path.join(TEMP_DIR, temp_audio_filename)
    
        try:
            convert(direct_url, temp_path)
    
            storage_client.upload_file(
                temp_path,
                yc_bucket,
                temp_audio_filename,
                ExtraArgs={"ContentType": "audio/mpeg"},
            )
    
            s3_url = f"https://storage.yandexcloud.net/{yc_bucket}/{temp_audio_filename}"
            operation_id = speechkit_client.start_operation(s3_url)
    
            sqs_client.send_message(
                QueueUrl=yc_ymq_url,
                MessageBody=json.dumps({
                    "task_id": task_id,
                    "operation_id": operation_id,
                    "is_processing": True
                }),
                DelaySeconds=30,
            )
    
        except Exception as e:
            logger.exception("Error while processing task %s", body)
            tasks_table.update_item(
                Key={"id": task_id},
                AttributeUpdates={
                    "status": {"Value": "error", "Action": "PUT"},
                    "error": {"Value": " ".join(e.args), "Action": "PUT"},
                },
            )
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)
    else:
        operation_id = body.get("operation_id")
        check_status(task_id, operation_id)


app = FastAPI()


@app.post("/")
async def handle(request: Request):
    try:
        payload = await request.json()
        messages = payload.get("messages", [])

        for msg in messages:
            body_str = (
                msg
                .get("details", {})
                .get("message", {})
                .get("body")
            )

            if not body_str:
                continue

            try:
                body = json.loads(body_str)
            except json.JSONDecodeError:
                logger.exception("Invalid JSON in message body")
                continue

            process_message(body)

        return Response(status_code=200)

    except Exception:
        logger.exception("Request processing error")
        return Response(status_code=500)
