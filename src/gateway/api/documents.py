"""
Document management API endpoints.
"""
from typing import List, Optional, Dict, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status, Request
from pydantic import BaseModel

from src.shared.database import get_pg_connection
from src.shared.logging import get_logger
from src.shared.exceptions import ValidationError, ProcessingError

logger = get_logger(__name__)
router = APIRouter()


class DocumentIngest(BaseModel):
    """Document ingestion request."""
    content: str
    title: Optional[str] = None
    type: str  # website, pdf, transcript, social
    source_url: Optional[str] = None
    project_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = {}


class DocumentResponse(BaseModel):
    """Document response model."""
    id: str
    project_id: Optional[str]
    title: Optional[str]
    type: str
    source_url: Optional[str]
    content_hash: str
    metadata: Dict[str, Any]
    created_at: str
    chunks_count: int


class ChunkResponse(BaseModel):
    """Chunk response model."""
    id: str
    chunk_index: int
    content: str
    metadata: Dict[str, Any]
    created_at: str


@router.post("/ingest", response_model=DocumentResponse)
async def ingest_document(
    request: Request,
    document: DocumentIngest,
    conn = Depends(get_pg_connection)
):
    """Ingest a new document for processing."""
    try:
        tenant_id = request.state.tenant_id
        schema = f"tenant_{tenant_id}"
        
        # Validate document type
        valid_types = ["website", "pdf", "transcript", "social"]
        if document.type not in valid_types:
            raise ValidationError(f"Invalid document type. Must be one of: {valid_types}")
        
        # Generate content hash for deduplication
        from src.shared.utils import generate_content_hash, generate_id
        content_hash = generate_content_hash(document.content)
        
        # Check for duplicate content
        existing_doc = await conn.fetchrow(
            f"SELECT id FROM {schema}.documents WHERE content_hash = $1",
            content_hash
        )
        
        if existing_doc:
            logger.info("Duplicate document detected", content_hash=content_hash)
            # Return existing document
            doc_data = await conn.fetchrow(
                f"""
                SELECT d.*, COUNT(c.id) as chunks_count
                FROM {schema}.documents d
                LEFT JOIN {schema}.content_chunks c ON d.id = c.document_id
                WHERE d.id = $1
                GROUP BY d.id
                """,
                existing_doc['id']
            )
            
            return DocumentResponse(
                id=str(doc_data['id']),
                project_id=str(doc_data['project_id']) if doc_data['project_id'] else None,
                title=doc_data['title'],
                type=doc_data['type'],
                source_url=doc_data['source_url'],
                content_hash=doc_data['content_hash'],
                metadata=doc_data['metadata'] or {},
                created_at=doc_data['created_at'].isoformat(),
                chunks_count=doc_data['chunks_count'] or 0
            )
        
        # Create new document record
        project_id = document.project_id or generate_id()
        doc_id = await conn.fetchval(
            f"""
            INSERT INTO {schema}.documents 
            (project_id, title, type, source_url, content_hash, metadata)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            project_id,
            document.title,
            document.type,
            document.source_url,
            content_hash,
            document.metadata
        )
        
        logger.info(
            "Document ingested",
            doc_id=str(doc_id),
            type=document.type,
            content_length=len(document.content)
        )
        
        # TODO: Trigger document processing workflow
        # This would typically send a message to the processing queue
        
        return DocumentResponse(
            id=str(doc_id),
            project_id=project_id,
            title=document.title,
            type=document.type,
            source_url=document.source_url,
            content_hash=content_hash,
            metadata=document.metadata or {},
            created_at="", # Will be filled from DB
            chunks_count=0  # Will be updated after processing
        )
        
    except ValidationError:
        raise
    except Exception as e:
        logger.error("Document ingestion error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document ingestion failed"
        )


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    request: Request,
    document_id: str,
    conn = Depends(get_pg_connection)
):
    """Get document by ID."""
    try:
        tenant_id = request.state.tenant_id
        schema = f"tenant_{tenant_id}"
        
        doc_data = await conn.fetchrow(
            f"""
            SELECT d.*, COUNT(c.id) as chunks_count
            FROM {schema}.documents d
            LEFT JOIN {schema}.content_chunks c ON d.id = c.document_id
            WHERE d.id = $1
            GROUP BY d.id
            """,
            document_id
        )
        
        if not doc_data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found"
            )
        
        return DocumentResponse(
            id=str(doc_data['id']),
            project_id=str(doc_data['project_id']) if doc_data['project_id'] else None,
            title=doc_data['title'],
            type=doc_data['type'],
            source_url=doc_data['source_url'],
            content_hash=doc_data['content_hash'],
            metadata=doc_data['metadata'] or {},
            created_at=doc_data['created_at'].isoformat(),
            chunks_count=doc_data['chunks_count'] or 0
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Get document error", document_id=document_id, exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve document"
        )


@router.get("/{document_id}/chunks", response_model=List[ChunkResponse])
async def get_document_chunks(
    request: Request,
    document_id: str,
    conn = Depends(get_pg_connection)
):
    """Get chunks for a document."""
    try:
        tenant_id = request.state.tenant_id
        schema = f"tenant_{tenant_id}"
        
        # Verify document exists
        doc = await conn.fetchrow(
            f"SELECT id FROM {schema}.documents WHERE id = $1",
            document_id
        )
        
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found"
            )
        
        # Get chunks
        chunks = await conn.fetch(
            f"""
            SELECT id, chunk_index, content, metadata, created_at
            FROM {schema}.content_chunks
            WHERE document_id = $1
            ORDER BY chunk_index
            """,
            document_id
        )
        
        return [
            ChunkResponse(
                id=chunk['id'],
                chunk_index=chunk['chunk_index'],
                content=chunk['content'],
                metadata=chunk['metadata'] or {},
                created_at=chunk['created_at'].isoformat()
            )
            for chunk in chunks
        ]
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Get document chunks error", document_id=document_id, exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve document chunks"
        )


@router.delete("/{document_id}")
async def delete_document(
    request: Request,
    document_id: str,
    conn = Depends(get_pg_connection)
):
    """Delete a document and its chunks."""
    try:
        tenant_id = request.state.tenant_id
        schema = f"tenant_{tenant_id}"
        
        # Delete document (chunks will be deleted by CASCADE)
        deleted = await conn.fetchval(
            f"DELETE FROM {schema}.documents WHERE id = $1 RETURNING id",
            document_id
        )
        
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found"
            )
        
        logger.info("Document deleted", document_id=document_id)
        
        return {"message": "Document deleted successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Delete document error", document_id=document_id, exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document"
        )


@router.get("/", response_model=List[DocumentResponse])
async def list_documents(
    request: Request,
    project_id: Optional[str] = None,
    type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    conn = Depends(get_pg_connection)
):
    """List documents with optional filtering."""
    try:
        tenant_id = request.state.tenant_id
        schema = f"tenant_{tenant_id}"
        
        # Build query with filters
        conditions = []
        params = []
        param_count = 0
        
        if project_id:
            param_count += 1
            conditions.append(f"d.project_id = ${param_count}")
            params.append(project_id)
        
        if type:
            param_count += 1
            conditions.append(f"d.type = ${param_count}")
            params.append(type)
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        param_count += 1
        limit_param = param_count
        params.append(limit)
        
        param_count += 1
        offset_param = param_count
        params.append(offset)
        
        query = f"""
            SELECT d.*, COUNT(c.id) as chunks_count
            FROM {schema}.documents d
            LEFT JOIN {schema}.content_chunks c ON d.id = c.document_id
            {where_clause}
            GROUP BY d.id
            ORDER BY d.created_at DESC
            LIMIT ${limit_param} OFFSET ${offset_param}
        """
        
        documents = await conn.fetch(query, *params)
        
        return [
            DocumentResponse(
                id=str(doc['id']),
                project_id=str(doc['project_id']) if doc['project_id'] else None,
                title=doc['title'],
                type=doc['type'],
                source_url=doc['source_url'],
                content_hash=doc['content_hash'],
                metadata=doc['metadata'] or {},
                created_at=doc['created_at'].isoformat(),
                chunks_count=doc['chunks_count'] or 0
            )
            for doc in documents
        ]
        
    except Exception as e:
        logger.error("List documents error", exc_info=e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list documents"
        )