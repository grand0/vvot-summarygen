from datetime import datetime
from datetime import timezone
import json
import os
import boto3
import uuid

from yadisk import YandexDiskClient


yadisk_client = None
boto_session = None
tasks_table = None
msg_queue = None

yc_sa_access_key = os.environ["YC_SA_ACCESS_KEY"]
yc_sa_secret_key = os.environ["YC_SA_SECRET_KEY"]
yc_zone = os.environ["YC_ZONE"]
yc_ymq_url = os.environ["YC_YMQ_URL"]
yc_ydb_docapi_url = os.environ["YC_YDB_DOCAPI_URL"]
tasks_table_name = os.environ["TASKS_TABLE_NAME"]


def get_yadisk_client():
    global yadisk_client
    if yadisk_client is not None:
        return yadisk_client
    
    yadisk_client = YandexDiskClient()
    return yadisk_client


def get_boto_session():
    global boto_session
    if boto_session is not None:
        return boto_session

    boto_session = boto3.Session(
        aws_access_key_id=yc_sa_access_key,
        aws_secret_access_key=yc_sa_secret_key
    )
    return boto_session


def get_msg_queue():
    global msg_queue
    if msg_queue is not None:
        return msg_queue

    msg_queue = get_boto_session().resource(
        service_name="sqs",
        endpoint_url="https://message-queue.api.cloud.yandex.net",
        region_name=yc_zone,
    ).Queue(yc_ymq_url)
    return msg_queue


def get_tasks_table():
    global tasks_table
    if tasks_table is not None:
        return tasks_table

    tasks_table = get_boto_session().resource(
        service_name="dynamodb",
        endpoint_url=yc_ydb_docapi_url,
        region_name=yc_zone,
    ).Table(tasks_table_name)
    return tasks_table


def create_task(title, yadisk_url):
    if not title or not yadisk_url:
        return {"statusCode": 400}
    
    task_id = str(uuid.uuid4())
    try:
        public_key = get_yadisk_client().get_public_key(yadisk_url)
        direct_url = get_yadisk_client().get_direct_url(public_key)
    except Exception as e:
        get_tasks_table().put_item(
            Item={
                "id": task_id,
                "title": title,
                "yadisk_url": yadisk_url,
                "status": "error",
                "error": ' '.join(e.args),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return {
            "statusCode": 200,
            "body": json.dumps({"task_id": task_id}),
        }

    get_tasks_table().put_item(
        Item={
            "id": task_id,
            "title": title,
            "yadisk_url": yadisk_url,
            "status": "queued",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    get_msg_queue().send_message(MessageBody=json.dumps({
        "task_id": task_id,
        "direct_url": direct_url,
        "is_processing": False
    }))
    return {
        "statusCode": 200,
        "body": json.dumps({"task_id": task_id}),
    }


def handler(event, context):
    body = json.loads(event['body'])
    return create_task(
        title=body.get('title'),
        yadisk_url=body.get('yadisk_url')
    )
