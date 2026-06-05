# ===========================================================================
# rag.py — Corrected for AzureOpenAI (GPT‑4.1 + Embeddings)
# ===========================================================================
import os
from azure.core.credentials import AzureKeyCredential
from azure.search.documents.indexes import SearchIndexClient, SearchIndexerClient
from azure.search.documents.indexes.models import (
    SearchIndex, SearchField, SearchFieldDataType, SimpleField, SearchableField,
    SearchIndexer, SearchIndexerDataSourceConnection, SearchIndexerDataContainer,
    IndexingParameters, VectorSearch, HnswAlgorithmConfiguration,
    VectorSearchProfile, HnswParameters
)
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery

from openai import AzureOpenAI

# ──────────────────────────────────────────────
# Azure Search Configuration
# ──────────────────────────────────────────────

search_service_endpoint = os.environ["SEARCH_ENDPOINT"]
search_admin_key = os.environ["SEARCH_ADMIN_KEY"]
blob_connection_string = os.environ["BLOB_CONNECTION_STRING"]
blob_container_name = "hisdata"

index_name = "leavedocumentsindex20aug"
data_source_name = "leavedocumentsdatasource20aug"
indexer_name = "leavedocumentsindexer20aug"

# ──────────────────────────────────────────────
# Azure OpenAI Configuration (Correct)
# ──────────────────────────────────────────────

AZURE_OPENAI_ENDPOINT = os.environ["AZURE_OPENAI_ENDPOINT"]
AZURE_OPENAI_KEY =os.environ["AZURE_OPENAI_API_KEY"]
AZURE_OPENAI_VERSION = "2024-12-01-preview"

EMBEDDING_DEPLOYMENT = "textembedding3large2222"

client = AzureOpenAI(
    api_key=AZURE_OPENAI_KEY,
    api_version=AZURE_OPENAI_VERSION,
    azure_endpoint=AZURE_OPENAI_ENDPOINT,
)

# ──────────────────────────────────────────────
# Azure Search Clients
# ──────────────────────────────────────────────

credential = AzureKeyCredential(search_admin_key)
index_client = SearchIndexClient(endpoint=search_service_endpoint, credential=credential)
indexer_client = SearchIndexerClient(endpoint=search_service_endpoint, credential=credential)
search_client = SearchClient(endpoint=search_service_endpoint, index_name=index_name, credential=credential)

# ──────────────────────────────────────────────
# Step 1: Create Data Source
# ──────────────────────────────────────────────

def create_data_source():
    data_source = SearchIndexerDataSourceConnection(
        name=data_source_name,
        type="azureblob",
        connection_string=blob_connection_string,
        container=SearchIndexerDataContainer(name=blob_container_name),
    )
    indexer_client.create_or_update_data_source_connection(data_source)
    print(f"Data Source '{data_source_name}' created successfully.")

# ──────────────────────────────────────────────
# Step 2: Create Index
# ──────────────────────────────────────────────

def create_index():

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="content", type=SearchFieldDataType.String, searchable=True),
        SimpleField(name="metadata_storage_path", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="metadata_storage_name", type=SearchFieldDataType.String, retrievable=True),
        SearchField(
            name="text_vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            vector_search_dimensions=3072,
            vector_search_configuration="my-vector-config",
            vector_search_profile_name="my-vector-profile",
        )
    ]

    vector_search_config = VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(
                name="my-vector-config",
                kind="hnsw",
                parameters=HnswParameters(
                    m=4,
                    ef_construction=400,
                    ef_search=500,
                    metric="cosine"
                )
            )
        ],
        profiles=[
            VectorSearchProfile(
                name="my-vector-profile",
                algorithm_configuration_name="my-vector-config"
            )
        ]
    )

    index = SearchIndex(
        name=index_name,
        fields=fields,
        vector_search=vector_search_config
    )

    index_client.create_or_update_index(index)
    print(f"Index '{index_name}' created successfully.")

# ──────────────────────────────────────────────
# Step 3: Create Indexer
# ──────────────────────────────────────────────

def create_skillset_and_indexer():

    parameters = IndexingParameters(
        configuration={
            "indexedFileNameExtensions": ".pdf",
            "dataToExtract": "contentAndMetadata"
        }
    )

    indexer = SearchIndexer(
        name=indexer_name,
        data_source_name=data_source_name,
        target_index_name=index_name,
        field_mappings=[],
        output_field_mappings=[],
        parameters=parameters
    )

    indexer_client.create_or_update_indexer(indexer)
    print(f"Indexer '{indexer_name}' created successfully.")

# ──────────────────────────────────────────────
# Step 4: Run Indexer
# ──────────────────────────────────────────────

def run_indexer():
    indexer_client.run_indexer(indexer_name)
    print(f"Indexer '{indexer_name}' is running.")

# ──────────────────────────────────────────────
# Step 5: Create Embeddings (Correct)
# ──────────────────────────────────────────────

def create_embeddings(query):
    response = client.embeddings.create(
        model=EMBEDDING_DEPLOYMENT,
        input=[query]
    )
    return response.data[0].embedding

# ──────────────────────────────────────────────
# Step 6: Vector Search
# ──────────────────────────────────────────────

def vector_search(query, top_k=5):

    embedding = create_embeddings(query)

    vector_query = VectorizedQuery(
        vector=embedding,
        fields="text_vector",
        kind="vector",
        k_nearest_neighbors=top_k
    )

    search_results = search_client.search(
        search_text=query,
        vector_queries=[vector_query],
        select=["content", "metadata_storage_name"],
        top=top_k
    )

    results = []
    for result in search_results:
        results.append({
            "content": result["content"],
            "source": result["metadata_storage_name"]
        })

    return results
