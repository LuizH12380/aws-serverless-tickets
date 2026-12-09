from datetime import UTC, datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from tickets.domain import Priority, Ticket
from tickets.repository import (
    OPEN_SHARDS,
    ConcurrentModificationError,
    DuplicateTicketError,
    DynamoDbTicketRepository,
    InMemoryTicketRepository,
    open_shard,
    ticket_key,
)

TABLE = "tickets-test"


def make_ticket(ticket_id="5f0c6d1e-8a51-4c43-9d55-1b2f3c4d5e6f", title="Sem rede"):
    return Ticket.open(
        ticket_id=ticket_id,
        title=title,
        description="Cabo solto",
        priority=Priority.CRITICA,
        opened_at=datetime(2026, 1, 10, 9, 0, tzinfo=UTC),
    )


@pytest.fixture
def dynamodb_table():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        table = resource.create_table(
            TableName=TABLE,
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
                {"AttributeName": "gsi1pk", "AttributeType": "S"},
                {"AttributeName": "gsi1sk", "AttributeType": "S"},
                {"AttributeName": "gsi2pk", "AttributeType": "S"},
                {"AttributeName": "gsi2sk", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "gsi1",
                    "KeySchema": [
                        {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                        {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "gsi2",
                    "KeySchema": [
                        {"AttributeName": "gsi2pk", "KeyType": "HASH"},
                        {"AttributeName": "gsi2sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield table


@pytest.fixture(params=["memoria", "dynamodb"])
def repository(request):
    if request.param == "memoria":
        return InMemoryTicketRepository()
    table = request.getfixturevalue("dynamodb_table")
    return DynamoDbTicketRepository(table)


def test_chave_de_particao_prefixada_pelo_tipo():
    assert ticket_key("abc") == {"pk": "TICKET#abc", "sk": "TICKET"}


def test_grava_e_recupera_chamado(repository):
    ticket = make_ticket()
    repository.add(ticket)
    assert repository.get(ticket.id) == ticket


def test_retorna_none_para_chamado_inexistente(repository):
    assert repository.get("00000000-0000-4000-8000-000000000000") is None


def test_nao_sobrescreve_chamado_existente(repository):
    repository.add(make_ticket(title="Original"))
    with pytest.raises(DuplicateTicketError):
        repository.add(make_ticket(title="Impostor"))
    assert repository.get(make_ticket().id).title == "Original"


def test_item_dynamodb_segue_o_desenho_de_chaves_do_adr(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["pk"] == f"TICKET#{ticket.id}"
    assert item["sk"] == "TICKET"
    assert item["entityType"] == "Ticket"
    assert item["priority"] == "critica"
    assert item["slaDueAt"] == "2026-01-10T13:00:00.000Z"


CHANGED_AT = datetime(2026, 1, 10, 10, 0, tzinfo=UTC)


def test_grava_mudanca_de_prioridade_com_historico(repository):
    ticket = make_ticket()
    repository.add(ticket)
    changed = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT, reason="Contornado")

    repository.update_priority(changed, expected_priority=Priority.CRITICA)

    assert repository.get(ticket.id) == changed


def test_mudancas_sucessivas_acumulam_historico(repository):
    ticket = make_ticket()
    repository.add(ticket)
    first = ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    repository.update_priority(first, expected_priority=Priority.CRITICA)
    second = first.change_priority(Priority.MEDIA, changed_at=CHANGED_AT + timedelta(hours=1))
    repository.update_priority(second, expected_priority=Priority.ALTA)

    stored = repository.get(ticket.id)
    assert stored == second
    assert len(stored.priority_history) == 2


def test_conflito_quando_prioridade_mudou_depois_da_leitura(repository):
    ticket = make_ticket()
    repository.add(ticket)
    # Duas requisições leram o chamado como "critica"; a primeira grava "alta".
    winner = ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    loser = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT)
    repository.update_priority(winner, expected_priority=Priority.CRITICA)

    with pytest.raises(ConcurrentModificationError):
        repository.update_priority(loser, expected_priority=Priority.CRITICA)

    assert repository.get(ticket.id) == winner


def test_conflito_quando_chamado_nao_existe(repository):
    changed = make_ticket().change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    with pytest.raises(ConcurrentModificationError):
        repository.update_priority(changed, expected_priority=Priority.CRITICA)
    assert repository.get(changed.id) is None


class _SpyTable:
    """Registra as operações chamadas na tabela e repassa para o moto."""

    def __init__(self, table):
        self._table = table
        self.meta = table.meta
        self.calls = []

    def __getattr__(self, name):
        self.calls.append(name)
        return getattr(self._table, name)


def test_mudanca_e_um_unico_update_item_que_preserva_os_demais_atributos(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    spy = _SpyTable(dynamodb_table)
    changed = ticket.change_priority(Priority.MEDIA, changed_at=CHANGED_AT, reason="Contornado")

    DynamoDbTicketRepository(spy).update_priority(changed, expected_priority=Priority.CRITICA)

    assert spy.calls == ["update_item"]
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["priority"] == "media"
    assert item["slaDueAt"] == "2026-01-11T09:00:00.000Z"
    assert item["title"] == "Sem rede"
    assert item["entityType"] == "Ticket"
    assert item["priorityHistory"] == [
        {
            "from": "critica",
            "to": "media",
            "changedAt": "2026-01-10T10:00:00.000Z",
            "reason": "Contornado",
        }
    ]


def test_mudanca_sem_historico_novo_nao_grava(repository):
    ticket = make_ticket()
    repository.add(ticket)
    with pytest.raises(ValueError):
        repository.update_priority(ticket, expected_priority=Priority.CRITICA)


# --- Listagem de chamados abertos (GSI esparso gsi1, ADR 0005) ----------------------------

T0 = datetime(2026, 1, 10, 9, 0, tzinfo=UTC)


def ticket_n(n, priority, opened_at=T0):
    return Ticket.open(
        ticket_id=f"00000000-0000-4000-8000-{n:012d}",
        title=f"Chamado {n}",
        description="Descrição",
        priority=priority,
        opened_at=opened_at,
    )


def test_shard_e_deterministico_e_espalha_os_chamados():
    ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(40)]
    shards = [open_shard(i) for i in ids]
    assert all(0 <= s < OPEN_SHARDS for s in shards)
    assert shards == [open_shard(i) for i in ids]
    assert len(set(shards)) == OPEN_SHARDS


def test_abertura_grava_chaves_do_indice_esparso(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["gsi1pk"] == f"STATUS#aberto#{open_shard(ticket.id)}"
    assert item["gsi1sk"] == item["slaDueAt"] == "2026-01-10T13:00:00.000Z"


def test_lista_abertos_do_prazo_mais_proximo_ao_mais_distante(repository):
    baixa, critica, media, alta = (
        ticket_n(1, Priority.BAIXA),
        ticket_n(2, Priority.CRITICA),
        ticket_n(3, Priority.MEDIA),
        ticket_n(4, Priority.ALTA),
    )
    for ticket in (baixa, critica, media, alta):
        repository.add(ticket)

    assert repository.list_open() == [critica, alta, media, baixa]


def test_empate_no_prazo_ordena_pelo_id(repository):
    tickets = [ticket_n(n, Priority.ALTA) for n in (7, 3, 5, 1)]
    for ticket in tickets:
        repository.add(ticket)
    assert [t.id for t in repository.list_open()] == sorted(t.id for t in tickets)


def test_filtra_por_prioridade(repository):
    for n, priority in enumerate([Priority.ALTA, Priority.BAIXA, Priority.ALTA, Priority.MEDIA]):
        repository.add(ticket_n(n, priority, opened_at=T0 + timedelta(minutes=n)))

    listed = repository.list_open(priority=Priority.ALTA)

    assert [t.id for t in listed] == [ticket_n(0, Priority.ALTA).id, ticket_n(2, Priority.ALTA).id]


def test_respeita_o_limite_mantendo_os_mais_urgentes(repository):
    for n in range(5):
        repository.add(ticket_n(n, Priority.MEDIA, opened_at=T0 + timedelta(hours=5 - n)))
    listed = repository.list_open(limit=2)
    assert [t.id for t in listed] == [
        ticket_n(4, Priority.MEDIA).id,
        ticket_n(3, Priority.MEDIA).id,
    ]


def test_limite_com_filtro_pagina_alem_dos_itens_descartados(repository):
    # Muitos chamados "baixa" com prazo anterior aos "critica": um Query com Limit + filtro
    # devolveria página vazia; o repositório precisa continuar paginando.
    for n in range(30):
        repository.add(ticket_n(n, Priority.BAIXA))
    later = T0 + timedelta(days=10)
    criticos = [ticket_n(100 + n, Priority.CRITICA, opened_at=later) for n in range(3)]
    for ticket in criticos:
        repository.add(ticket)

    assert repository.list_open(priority=Priority.CRITICA, limit=2) == criticos[:2]


def test_lista_vazia(repository):
    assert repository.list_open() == []


def test_mudanca_de_prioridade_reordena_a_listagem(repository):
    first, second = ticket_n(1, Priority.ALTA), ticket_n(2, Priority.BAIXA)
    repository.add(first)
    repository.add(second)
    promoted = second.change_priority(Priority.CRITICA, changed_at=CHANGED_AT)

    repository.update_priority(promoted, expected_priority=Priority.BAIXA)

    assert [t.id for t in repository.list_open()] == [second.id, first.id]


def test_mudanca_de_prioridade_atualiza_gsi1sk(dynamodb_table):
    ticket = make_ticket()
    repository = DynamoDbTicketRepository(dynamodb_table)
    repository.add(ticket)
    changed = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT)

    repository.update_priority(changed, expected_priority=Priority.CRITICA)

    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["gsi1sk"] == item["slaDueAt"] == "2026-01-13T09:00:00.000Z"


def test_listagem_usa_query_no_indice_e_nunca_scan(dynamodb_table):
    DynamoDbTicketRepository(dynamodb_table).add(make_ticket())
    spy = _SpyTable(dynamodb_table)

    DynamoDbTicketRepository(spy).list_open()

    assert set(spy.calls) == {"query"}
    assert spy.calls.count("query") == OPEN_SHARDS


# --- Fechamento e vencidos (gsi1 -> gsi2, ADR 0006) ---------------------------------------

CLOSED_AT = datetime(2026, 1, 10, 15, 0, tzinfo=UTC)


def close(repository, ticket, closed_at=CLOSED_AT, resolution="Resolvido"):
    closed = ticket.close(closed_at=closed_at, resolution=resolution)
    repository.close(closed)
    return closed


def test_grava_fechamento(repository):
    ticket = make_ticket()
    repository.add(ticket)

    closed = close(repository, ticket)

    assert repository.get(ticket.id) == closed


def test_fechamento_troca_o_chamado_de_indice(dynamodb_table):
    ticket = make_ticket()
    repository = DynamoDbTicketRepository(dynamodb_table)
    repository.add(ticket)

    close(repository, ticket)

    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert "gsi1pk" not in item
    assert "gsi1sk" not in item
    assert item["gsi2pk"] == f"STATUS#fechado#{open_shard(ticket.id)}"
    assert item["gsi2sk"] == item["closedAt"] == "2026-01-10T15:00:00.000Z"
    assert item["status"] == "fechado"
    assert item["resolution"] == "Resolvido"
    assert item["title"] == "Sem rede"


def test_abertura_nao_grava_chaves_de_fechados(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert "gsi2pk" not in item


def test_fechamento_e_um_unico_update_item(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    spy = _SpyTable(dynamodb_table)

    DynamoDbTicketRepository(spy).close(ticket.close(closed_at=CLOSED_AT))

    assert spy.calls == ["update_item"]


def test_nao_fecha_duas_vezes(repository):
    ticket = make_ticket()
    repository.add(ticket)
    first = close(repository, ticket)
    # Outra requisição leu o chamado ainda aberto e tenta fechar depois.
    late = ticket.close(closed_at=CLOSED_AT + timedelta(hours=1), resolution="Tarde")

    with pytest.raises(ConcurrentModificationError):
        repository.close(late)

    assert repository.get(ticket.id) == first


def test_nao_fecha_chamado_inexistente(repository):
    with pytest.raises(ConcurrentModificationError):
        repository.close(make_ticket().close(closed_at=CLOSED_AT))
    assert repository.get(make_ticket().id) is None


def test_fechar_exige_chamado_fechado(repository):
    ticket = make_ticket()
    repository.add(ticket)
    with pytest.raises(ValueError):
        repository.close(ticket)


def test_mudanca_de_prioridade_falha_se_fechado_depois_da_leitura(repository):
    ticket = make_ticket()
    repository.add(ticket)
    changed = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT)
    closed = close(repository, ticket)

    with pytest.raises(ConcurrentModificationError):
        repository.update_priority(changed, expected_priority=Priority.CRITICA)

    assert repository.get(ticket.id) == closed


def test_fechado_sai_da_listagem_de_abertos(repository):
    first, second = ticket_n(1, Priority.ALTA), ticket_n(2, Priority.BAIXA)
    repository.add(first)
    repository.add(second)

    close(repository, first)

    assert [t.id for t in repository.list_open()] == [second.id]


def test_lista_fechados_do_mais_recente_ao_mais_antigo(repository):
    tickets = [ticket_n(n, Priority.MEDIA) for n in range(4)]
    for ticket in tickets:
        repository.add(ticket)
    closed = [
        close(repository, ticket, closed_at=CLOSED_AT + timedelta(minutes=m))
        for ticket, m in zip(tickets[:3], (5, 1, 9), strict=True)
    ]

    listed = repository.list_closed()

    assert listed == [closed[2], closed[0], closed[1]]


def test_lista_fechados_com_filtro_e_limite(repository):
    for n, priority in enumerate([Priority.ALTA, Priority.BAIXA, Priority.ALTA, Priority.ALTA]):
        ticket = ticket_n(n, priority)
        repository.add(ticket)
        close(repository, ticket, closed_at=CLOSED_AT + timedelta(minutes=n))

    listed = repository.list_closed(priority=Priority.ALTA, limit=2)

    assert [t.id for t in listed] == [ticket_n(3, Priority.ALTA).id, ticket_n(2, Priority.ALTA).id]


def test_lista_fechados_vazia(repository):
    repository.add(make_ticket())
    assert repository.list_closed() == []


NOW = datetime(2026, 1, 10, 20, 0, tzinfo=UTC)


def test_lista_so_vencidos(repository):
    # Abertos às 09:00: crítica vence 13:00, alta 17:00, média amanhã, baixa em 3 dias.
    baixa, critica, media, alta = (
        ticket_n(1, Priority.BAIXA),
        ticket_n(2, Priority.CRITICA),
        ticket_n(3, Priority.MEDIA),
        ticket_n(4, Priority.ALTA),
    )
    for ticket in (baixa, critica, media, alta):
        repository.add(ticket)

    assert repository.list_open(due_before=NOW) == [critica, alta]
    assert repository.list_open(due_before=NOW, priority=Priority.ALTA) == [alta]
    assert repository.list_open(due_before=NOW, limit=1) == [critica]


def test_prazo_exatamente_agora_nao_esta_vencido(repository):
    critica = ticket_n(1, Priority.CRITICA)
    repository.add(critica)
    assert repository.list_open(due_before=critica.sla_due_at) == []


class _QuerySpyTable(_SpyTable):
    def __init__(self, table):
        super().__init__(table)
        self.queries = []

    def query(self, **params):
        self.queries.append(params)
        return self._table.query(**params)


def test_vencidos_usam_condicao_de_chave_e_nao_filtro(dynamodb_table):
    DynamoDbTicketRepository(dynamodb_table).add(make_ticket())
    spy = _QuerySpyTable(dynamodb_table)

    DynamoDbTicketRepository(spy).list_open(due_before=NOW)

    assert len(spy.queries) == OPEN_SHARDS
    for params in spy.queries:
        assert params["IndexName"] == "gsi1"
        assert params["KeyConditionExpression"] == "gsi1pk = :pk AND gsi1sk < :now"
        assert params["ExpressionAttributeValues"][":now"] == "2026-01-10T20:00:00.000Z"
        assert "FilterExpression" not in params


def test_listagem_de_fechados_usa_query_descendente_no_gsi2(dynamodb_table):
    DynamoDbTicketRepository(dynamodb_table).add(make_ticket())
    spy = _QuerySpyTable(dynamodb_table)

    DynamoDbTicketRepository(spy).list_closed()

    assert len(spy.queries) == OPEN_SHARDS
    assert {p["IndexName"] for p in spy.queries} == {"gsi2"}
    assert all(p["ScanIndexForward"] is False for p in spy.queries)
