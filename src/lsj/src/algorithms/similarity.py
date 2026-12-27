# -*- coding: utf-8 -*-
"""
文本相似度分析模块。

职责：
    基于 TF-IDF、编辑距离与可选词向量能力，对文本执行相似度计算、聚类与重复检测。

适用场景：
    - 检测重复或高度相似的浏览记录；
    - 发现内容同质化现象；
    - 为上层评估模块提供多样性与相似度特征。
"""

from collections import Counter
import errno
import json
import math
import os
import pickle
import secrets
import warnings
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Any, Set, Union

import jieba
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel
from sklearn.cluster import KMeans, DBSCAN, MiniBatchKMeans

from utils.logger import setup_logger


logger = setup_logger(__name__, "similarity.log")
_STOPWORDS_FILE_CACHE: Dict[str, Set[str]] = {}
_PORTABLE_FORMAT = "idm-similarity-tfidf-v1"


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"Invalid JSON numeric constant: {token}")


def _require_unsafe_pickle(allow_unsafe_pickle: bool, artifact_label: str) -> None:
    """Gate pickle.load behind explicit keyword-only opt-in."""
    if not allow_unsafe_pickle:
        raise ValueError(
            f"Refusing to unpickle {artifact_label}. "
            "Pass allow_unsafe_pickle=True only for trusted local artifacts."
        )
    warnings.warn(
        f"Unpickling {artifact_label} is unsafe and deprecated; "
        "use load_portable_model() instead.",
        DeprecationWarning,
        stacklevel=3,
    )


def _fsync_directory(path: Path) -> None:
    """Flush directory entry metadata on POSIX (no-op on Windows)."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in {errno.EINVAL, errno.EBADF, errno.EROFS}:
            return
        raise
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in {errno.EINVAL, errno.EBADF, errno.EROFS}:
                raise
    finally:
        os.close(fd)


def _create_private_temp_file(target_path: Path) -> Tuple[Path, int]:
    """Create a unique sibling temp file with O_EXCL and mode 0o600."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    for _ in range(32):
        candidate = target_path.with_name(f".{target_path.name}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(candidate, flags, 0o600)
        except FileExistsError:
            continue
        return candidate, fd
    raise RuntimeError(f"Failed to allocate unique temp file for {target_path.name}")


def _validate_df_param(value: Any, name: str) -> Union[int, float]:
    """Validate sklearn TfidfVectorizer min_df / max_df parameter."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name}: boolean is not allowed")
    if isinstance(value, int):
        if value < 1:
            raise ValueError(f"Invalid {name}: integer must be >= 1")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0.0 or value > 1.0:
            raise ValueError(f"Invalid {name}: float must be finite and in [0.0, 1.0]")
        return value
    raise ValueError(f"Invalid {name}: expected int or float")


class SimilarityAnalyzer:
    """
    文本相似度分析主入口。

    负责维护分词、TF-IDF 向量化、相似度计算、聚类和模型持久化等状态。
    """

    # ==================== 类常量 ====================
    SIMILARITY_HIGH = "High"      # 高相似度 (>0.8)
    SIMILARITY_MEDIUM = "Medium"  # 中等相似度 (0.5-0.8)
    SIMILARITY_LOW = "Low"        # 低相似度 (<0.5)

    def __init__(
        self,
        stopwords_path: Optional[str] = None,
        use_word_vectors: bool = False,
        word_vector_model: Optional[str] = None,
        max_features: int = 5000
    ):
        """
        初始化相似度分析器

        参数:
            stopwords_path: 停用词文件路径
            use_word_vectors: 是否使用词向量（需安装 gensim）
            word_vector_model: 词向量模型路径（如 Word2Vec）
            max_features: TF-IDF 最大特征数
        """
        default_stopwords_path = Path(__file__).resolve().parent / "rules" / "hit_stopwords.txt"
        self.stopwords_path = str(default_stopwords_path if stopwords_path is None else stopwords_path)
        self.stopwords = self._load_stopwords()

        # TF-IDF 向量化器：统一负责中文分词后的特征抽取。
        self.vectorizer = TfidfVectorizer(
            max_features=max_features,
            tokenizer=self._tokenize,
            token_pattern=None,
            lowercase=True,
            ngram_range=(1, 4),   # 允许 1~4 gram，兼顾短语与局部上下文
            dtype=np.float32,
            sublinear_tf=True,
            norm="l2"
        )

        self.tfidf_matrix = None
        self.documents: List[str] = []
        self._doc_indices: List[int] = []  # TF-IDF 行号到原始输入索引的映射

        # 词向量相关：仅在显式开启时参与语义相似度计算。
        self.use_word_vectors = use_word_vectors
        self.word_vectors = None

        if use_word_vectors and word_vector_model:
            self._load_word_vectors(word_vector_model)

        logger.info("SimilarityAnalyzer 初始化完成")

    # ==================== 私有方法 ====================

    def _load_stopwords(self) -> Set[str]:
        """
        加载停用词

        返回:
            Set[str]: 停用词集合
        """
        if not self.stopwords_path or not Path(self.stopwords_path).exists():
            logger.warning(f"停用词文件不存在: {self.stopwords_path}")
            return set()

        resolved_key = str(Path(self.stopwords_path).resolve())
        if resolved_key in _STOPWORDS_FILE_CACHE:
            return set(_STOPWORDS_FILE_CACHE[resolved_key])

        try:
            with open(self.stopwords_path, "r", encoding="utf-8") as f:
                stopwords = {line.strip() for line in f if line.strip()}
            _STOPWORDS_FILE_CACHE[resolved_key] = stopwords
            logger.info(f"加载停用词 {len(stopwords)} 个")
            return set(stopwords)
        except Exception as e:
            logger.error(f"加载停用词失败: {e}")
            return set()

    def _tokenize(self, text: str) -> List[str]:
        """
        分词并去除停用词

        参数:
            text: 待分词文本

        返回:
            List[str]: 分词结果
        """
        if text is None or pd.isna(text):
            return []

        try:
            words = jieba.lcut(str(text))
            # 过滤停用词和纯空白 token，降低噪声特征对相似度的干扰。
            filtered = [w for w in words if w.strip() and w not in self.stopwords]
            return filtered
        except Exception as e:
            logger.error("分词失败 (%s)", type(e).__name__)
            return []

    def _load_word_vectors(self, model_path: str) -> None:
        """
        加载词向量模型（Word2Vec/FastText）

        参数:
            model_path: 模型文件路径
        """
        try:
            from gensim.models import KeyedVectors

            logger.info(f"加载词向量模型: {model_path}")
            self.word_vectors = KeyedVectors.load_word2vec_format(
                model_path,
                binary=True
            )
            logger.info("词向量模型加载成功")
        except ImportError:
            logger.error("gensim 未安装，无法使用词向量功能")
            self.use_word_vectors = False
        except Exception as e:
            logger.error(f"加载词向量模型失败: {e}")
            self.use_word_vectors = False

    def _text_to_vector(self, text: str) -> Optional[np.ndarray]:
        """
        将文本转换为平均词向量

        参数:
            text: 输入文本

        返回:
            np.ndarray 或 None
        """
        if not self.word_vectors:
            return None

        words = self._tokenize(text)
        if not words:
            return None

        vectors = []
        for word in words:
            try:
                vectors.append(self.word_vectors[word])
            except KeyError:
                # OOV（未登录词）直接忽略，避免词向量查找失败打断流程。
                continue

        if not vectors:
            return None

        return np.mean(vectors, axis=0)

    def _calculate_edit_distance(self, text1: str, text2: str) -> int:
        """
        计算编辑距离（Levenshtein Distance）
        使用滚动数组优化，空间复杂度 O(min(m,n))

        参数:
            text1: 文本1
            text2: 文本2

        返回:
            int: 编辑距离
        """
        if not text1 or not text2:
            return max(len(text1 or ""), len(text2 or ""))
        if text1 == text2:
            return 0

        # Fast-path common prefix and suffix before DP.
        prefix_len = 0
        min_len = min(len(text1), len(text2))
        while prefix_len < min_len and text1[prefix_len] == text2[prefix_len]:
            prefix_len += 1
        s1 = text1[prefix_len:]
        s2 = text2[prefix_len:]
        suffix_len = 0
        rem_min = min(len(s1), len(s2))
        while suffix_len < rem_min and s1[len(s1) - 1 - suffix_len] == s2[len(s2) - 1 - suffix_len]:
            suffix_len += 1
        if suffix_len:
            s1 = s1[:-suffix_len]
            s2 = s2[:-suffix_len]
        if not s1 or not s2:
            return max(len(s1), len(s2))

        # Guard against quadratic CPU blowup on huge differing strings via O(m+n) multiset bound.
        if len(s1) * len(s2) > 1_000_000:
            overlap = sum((Counter(s1) & Counter(s2)).values())
            approx = max(len(s1), len(s2)) - overlap
            return max(1, approx)

        # 确保 s1 是较短的字符串，以降低滚动数组实现的空间占用。
        if len(s1) > len(s2):
            s1, s2 = s2, s1

        m, n = len(s1), len(s2)

        # prev[j] 表示上一行 dp[i-1][j]，curr[j] 表示当前行 dp[i][j]。
        prev = list(range(n + 1))  # 初始化第 0 行：[0, 1, 2, ..., n]
        curr = [0] * (n + 1)

        # 状态转移：删除、插入、替换三种操作中取最小代价。
        for i in range(1, m + 1):
            curr[0] = i  # 边界：dp[i][0] = i

            for j in range(1, n + 1):
                if s1[i - 1] == s2[j - 1]:
                    # 字符相同，不需要操作
                    curr[j] = prev[j - 1]
                else:
                    curr[j] = min(
                        prev[j] + 1,      # 删除 s1[i-1]
                        curr[j - 1] + 1,  # 插入 s2[j-1]
                        prev[j - 1] + 1   # 替换 s1[i-1] -> s2[j-1]
                    )

            prev, curr = curr, prev

        return prev[n]

    def _similarity_to_category(self, score: float) -> str:
        """将连续相似度分数映射为高/中/低三档类别。"""
        if score >= 0.8:
            return self.SIMILARITY_HIGH
        elif score >= 0.5:
            return self.SIMILARITY_MEDIUM
        else:
            return self.SIMILARITY_LOW

    # ==================== 核心公共方法 ====================

    def fit(self, texts: List[str]) -> "SimilarityAnalyzer":
        """
        训练 TF-IDF 模型（必须先调用）

        参数:
            texts: 原始文本列表（允许包含空值）

        返回:
            self
        """
        if not texts:
            logger.error("输入文本列表为空")
            raise ValueError("texts cannot be empty")

        logger.info(f"开始训练 TF-IDF 模型，文档数: {len(texts)}")

        valid_pairs = [
            (idx, str(t))
            for idx, t in enumerate(texts)
            if t is not None and not pd.isna(t) and str(t).strip()
        ]

        if not valid_pairs:
            logger.error("没有有效的文本")
            raise ValueError("No valid texts found")

        doc_indices = [idx for idx, _ in valid_pairs]
        documents = [txt for _, txt in valid_pairs]

        # 稀疏 TF-IDF 矩阵，仅对有效文本建模；成功后原子提交全部状态。
        tfidf_matrix = self.vectorizer.fit_transform(documents)
        self._doc_indices = doc_indices
        self.documents = documents
        self.tfidf_matrix = tfidf_matrix

        logger.info(f"TF-IDF 矩阵形状: {self.tfidf_matrix.shape}")
        return self

    def calculate_cosine_similarity(self, text1: str, text2: str) -> float:
        """
        计算两个文本的余弦相似度（L2 下 linear_kernel 等价余弦）
        """
        if not text1 or not text2 or pd.isna(text1) or pd.isna(text2):
            logger.warning("输入文本为空")
            return 0.0

        try:
            if self.tfidf_matrix is None:
                # 若尚未 fit，使用临时局部 TfidfVectorizer 计算两段文本相似度，绝不污染 self.vectorizer 状态。
                temp_vectorizer = TfidfVectorizer(
                    max_features=getattr(self.vectorizer, "max_features", 5000),
                    tokenizer=self._tokenize,
                    token_pattern=None,
                    lowercase=bool(getattr(self.vectorizer, "lowercase", True)),
                    ngram_range=getattr(self.vectorizer, "ngram_range", (1, 4)),
                    dtype=getattr(self.vectorizer, "dtype", np.float32),
                    sublinear_tf=bool(getattr(self.vectorizer, "sublinear_tf", True)),
                    norm=getattr(self.vectorizer, "norm", "l2"),
                )
                mat = temp_vectorizer.fit_transform([str(text1), str(text2)])
                similarity = linear_kernel(mat[0:1], mat[1:2])[0][0]
                return float(similarity)

            vec1 = self.vectorizer.transform([str(text1)])
            vec2 = self.vectorizer.transform([str(text2)])

            similarity = linear_kernel(vec1, vec2)[0][0]
            return float(similarity)

        except Exception as e:
            logger.error(f"计算余弦相似度失败: {e}")
            return 0.0

    def calculate_semantic_similarity(self, text1: str, text2: str) -> Optional[float]:
        """
        计算语义相似度（基于词向量）

        返回:
            float 或 None（词向量不可用时）
        """
        if not self.use_word_vectors or self.word_vectors is None:
            logger.warning("词向量模型未加载")
            return None

        vec1 = self._text_to_vector(text1)
        vec2 = self._text_to_vector(text2)

        if vec1 is None or vec2 is None:
            return 0.0

        arr1 = np.asarray(vec1, dtype=np.float64)
        arr2 = np.asarray(vec2, dtype=np.float64)
        if not (np.all(np.isfinite(arr1)) and np.all(np.isfinite(arr2))):
            logger.warning("词向量包含非有限值，无法计算语义相似度")
            return None

        # 防止除以 0 或非有限范数，避免 NaN/Inf。
        denom = float(np.linalg.norm(arr1) * np.linalg.norm(arr2))
        if not math.isfinite(denom):
            logger.warning("词向量范数乘积非有限，无法计算语义相似度")
            return None
        if denom == 0.0:
            return 0.0

        similarity = float(np.dot(arr1, arr2) / denom)
        if not math.isfinite(similarity):
            logger.warning("语义相似度计算结果为非有限值")
            return None
        return similarity

    def calculate_edit_similarity(self, text1: str, text2: str, normalize: bool = True) -> float:
        """
        计算编辑距离相似度
        """
        if text1 is None or text2 is None or pd.isna(text1) or pd.isna(text2):
            return 0.0

        text1 = str(text1)
        text2 = str(text2)

        if not text1 and not text2:
            return 1.0 if normalize else 0.0
        if not text1 or not text2:
            return 0.0 if normalize else float(max(len(text1), len(text2)))

        distance = self._calculate_edit_distance(text1, text2)

        if normalize:
            max_len = max(len(text1), len(text2))
            return 1.0 - (distance / max_len) if max_len > 0 else 1.0

        return float(distance)

    def find_similar_texts(self, query: str, top_k: int = 5, threshold: float = 0.3) -> List[Tuple[int, float]]:
        """
        查找与 query 最相似的文档

        返回:
            [(原始文档索引, 相似度), ...]
        """
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
            raise ValueError("top_k must be a non-negative integer")
        if self.tfidf_matrix is None:
            logger.error("请先调用 fit() 方法训练模型")
            raise ValueError("Model not fitted. Call fit() first.")
        if top_k == 0:
            return []

        if not query or pd.isna(query):
            logger.warning("查询文本为空")
            return []

        try:
            query_vec = self.vectorizer.transform([str(query)])

            similarities = linear_kernel(query_vec, self.tfidf_matrix).ravel()

            valid_indices = np.where(similarities >= threshold)[0]
            if len(valid_indices) == 0:
                logger.info("没有找到相似度超过阈值的文档")
                return []

            sorted_indices = valid_indices[np.argsort(-similarities[valid_indices])][:top_k]

            # 返回原始索引，避免过滤空文本后出现索引错位。
            results = [(int(self._doc_indices[i]), float(similarities[i])) for i in sorted_indices]

            logger.info(f"找到 {len(results)} 个相似文档")
            return results

        except Exception as e:
            logger.error(f"查找相似文本失败: {e}")
            return []

    def detect_duplicates(self, texts: List[str], threshold: float = 0.9) -> List[Tuple[int, int, float]]:
        """
        检测重复或高度相似文本

        返回:
            [(原始索引1, 原始索引2, 相似度), ...]
        """
        if not texts:
            logger.warning("输入文本列表为空")
            return []

        logger.info(f"开始检测重复文本，阈值: {threshold}")

        try:
            self.fit(texts)
        except ValueError:
            return []

        # 稀疏矩阵乘法：X @ X.T，直接获得两两文档点积。
        # 因为 TF-IDF 已做 L2 归一化，所以点积可直接视为余弦相似度。
        X = self.tfidf_matrix.tocsr()
        sim_coo = (X @ X.T).tocoo()

        duplicates = []
        for i, j, v in zip(sim_coo.row, sim_coo.col, sim_coo.data):
            # 只取上三角，避免重复配对，同时排除文本与自身的比较。
            if i < j and v >= threshold:
                orig_i = self._doc_indices[i]
                orig_j = self._doc_indices[j]
                duplicates.append((int(orig_i), int(orig_j), float(v)))

        # 按相似度降序排列，便于业务优先处理最相似的样本。
        duplicates.sort(key=lambda x: x[2], reverse=True)

        logger.info(f"检测到 {len(duplicates)} 对重复文本")
        return duplicates

    def cluster_texts(
        self,
        texts: List[str],
        n_clusters: Optional[int] = None,
        method: str = "kmeans",
        min_samples: int = 2
    ) -> np.ndarray:
        """
        对文本进行聚类

        参数:
            texts: 文本列表
            n_clusters: 聚类数量（KMeans 必需）
            method: 'kmeans' 或 'dbscan'
            min_samples: DBSCAN 最小样本数

        返回:
            np.ndarray: 聚类标签（顺序对应“有效文本”）
        """
        if not texts:
            logger.error("输入文本列表为空")
            raise ValueError("texts cannot be empty")

        if method == "kmeans" and n_clusters is not None:
            if isinstance(n_clusters, bool) or not isinstance(n_clusters, (int, np.integer)):
                raise ValueError(f"n_clusters must be an integer, got {type(n_clusters).__name__}")
            n_clusters = int(n_clusters)
            if n_clusters <= 0:
                raise ValueError(f"n_clusters must be positive, got {n_clusters}")

        logger.info(f"开始文本聚类，方法: {method}")
        self.fit(texts)

        if method == "kmeans":
            n_docs = len(self.documents)
            if n_docs < 2:
                raise ValueError(
                    f"kmeans clustering requires at least 2 valid documents, got {n_docs}"
                )
            if n_clusters is None:
                n_clusters = max(2, min(n_docs, int(np.sqrt(n_docs / 2))))
                logger.info(f"自动确定聚类数: {n_clusters}")
            elif n_clusters > n_docs:
                raise ValueError(
                    f"n_clusters must be in [1, {n_docs}], got {n_clusters}"
                )

            if len(self.documents) > 2000:
                clusterer = MiniBatchKMeans(
                    n_clusters=n_clusters,
                    random_state=42,
                    batch_size=1024,
                    n_init="auto"
                )
            else:
                clusterer = KMeans(
                    n_clusters=n_clusters,
                    random_state=42,
                    n_init="auto"
                )

            labels = clusterer.fit_predict(self.tfidf_matrix)

        elif method == "dbscan":
            # 使用稀疏矩阵，避免 toarray() 带来的额外内存压力。
            clusterer = DBSCAN(
                eps=0.5,
                min_samples=min_samples,
                metric="cosine"
            )
            labels = clusterer.fit_predict(self.tfidf_matrix)

        else:
            logger.error(f"不支持的聚类方法: {method}")
            raise ValueError(f"Unsupported clustering method: {method}")

        unique_labels = len(set(labels)) - (1 if -1 in labels else 0)
        logger.info(f"聚类完成，共 {unique_labels} 个簇")
        return labels

    def batch_calculate_similarity(
        self,
        df: pd.DataFrame,
        text_column: str = "title",
        reference_column: Optional[str] = None
    ) -> pd.DataFrame:
        """
        批量计算相似度

        参数:
            df: 输入 DataFrame
            text_column: 文本列名
            reference_column: 参考列名（如果为 None，则计算相邻两条）

        返回:
            pd.DataFrame。无前驱、空文本或零向量的比较为 NaN，并标记
            similarity_valid=False；有效的零相似度仍保留为 0。
        """
        if text_column not in df.columns:
            logger.error(f"列 '{text_column}' 不存在")
            raise ValueError(f"Column '{text_column}' not found")

        if df.empty:
            logger.warning("输入 DataFrame 为空")
            return df

        logger.info(f"开始批量计算相似度，数据量: {len(df)}")
        result_df = df.copy()

        if reference_column:
            if reference_column not in df.columns:
                logger.error(f"参考列 '{reference_column}' 不存在")
                raise ValueError(f"Reference column '{reference_column}' not found")

            # 统一处理缺失值，避免 transform 阶段报错。
            texts = result_df[text_column].fillna("").astype(str).tolist()
            refs = result_df[reference_column].fillna("").astype(str).tolist()

            try:
                self.fit(texts + refs)
            except ValueError as exc:
                if all(not t.strip() for t in texts + refs) or "empty vocabulary" in str(exc):
                    result_df["similarity"] = float("nan")
                    result_df["similarity_valid"] = False
                    return result_df
                raise

            A = self.vectorizer.transform(texts)
            B = self.vectorizer.transform(refs)

            # 行对行点积（L2 归一化下即余弦相似度），向量化方式快于逐行循环。
            sims = np.asarray(A.multiply(B).sum(axis=1)).ravel()
            valid = ((A.getnnz(axis=1) > 0) & (B.getnnz(axis=1) > 0) & np.isfinite(sims)
                     & (sims >= -1e-6) & (sims <= 1 + 1e-6))
            # TF-IDF float32 dot products may exceed one by rounding error.
            result_df["similarity"] = np.where(valid, np.clip(sims, 0.0, 1.0), np.nan)
            result_df["similarity_valid"] = valid

        else:
            texts = result_df[text_column].fillna("").astype(str).tolist()

            # 空文本没有可比较的内容，不能把缺失测量写成零。
            if all(not t.strip() for t in texts):
                result_df["similarity_to_previous"] = float("nan")
                result_df["similarity_valid"] = False
                return result_df

            # 训练词表，确保后续相邻比较使用同一特征空间。
            try:
                self.fit(texts)
            except ValueError as exc:
                if "empty vocabulary" in str(exc):
                    result_df["similarity_to_previous"] = float("nan")
                    result_df["similarity_valid"] = False
                    return result_df
                raise

            # 一次性向量化后，相邻行做稀疏点积，避免重复 transform。
            vecs = self.vectorizer.transform(texts)

            nonempty_vectors = vecs.getnnz(axis=1) > 0
            similarities = [float("nan")]  # 第一条记录没有“上一条”可供比较
            for i in range(1, len(texts)):
                if not (nonempty_vectors[i - 1] and nonempty_vectors[i]):
                    similarities.append(float("nan"))
                    continue
                sim = float(vecs[i - 1].multiply(vecs[i]).sum())
                sim = (float(np.clip(sim, 0.0, 1.0))
                       if np.isfinite(sim) and -1e-6 <= sim <= 1 + 1e-6 else float("nan"))
                similarities.append(sim)

            result_df["similarity_to_previous"] = similarities
            result_df["similarity_valid"] = np.isfinite(similarities)

        logger.info("批量相似度计算完成")
        return result_df

    # ==================== 模型持久化 ====================

    @staticmethod
    def _portable_paths(path: Union[str, Path]) -> Tuple[Path, Path]:
        base = Path(path)
        if base.suffix.lower() in {".json", ".npz"}:
            base = base.with_suffix("")
        return base.with_suffix(".json"), base.with_suffix(".npz")

    def save_portable_model(self, path: Union[str, Path]) -> Tuple[Path, Path]:
        """Save portable JSON metadata + NPZ numeric arrays (no pickle, no raw documents)."""
        meta_path, arrays_path = self._portable_paths(path)
        meta_path.parent.mkdir(parents=True, exist_ok=True)

        vocab_raw = getattr(self.vectorizer, "vocabulary_", None)
        if not isinstance(vocab_raw, dict) or not vocab_raw:
            raise ValueError("Model is not fitted; call fit() before save_portable_model().")
        vocabulary = {str(k): int(v) for k, v in vocab_raw.items()}

        use_idf = bool(getattr(self.vectorizer, "use_idf", True))
        if use_idf:
            idf_arr = np.asarray(self.vectorizer.idf_, dtype=np.float64)
            if idf_arr.ndim != 1 or idf_arr.shape[0] != len(vocabulary) or not np.all(np.isfinite(idf_arr)):
                raise ValueError("Invalid IDF array state.")
        else:
            idf_arr = np.ones(len(vocabulary), dtype=np.float64)

        arrays: Dict[str, np.ndarray] = {
            "idf": idf_arr,
            "doc_indices": np.asarray(self._doc_indices, dtype=np.int64),
        }
        has_matrix = self.tfidf_matrix is not None
        if has_matrix:
            csr = self.tfidf_matrix.tocsr()
            data_arr = np.asarray(csr.data, dtype=np.float32)
            if not np.all(np.isfinite(data_arr)):
                raise ValueError("TF-IDF matrix contains non-finite values.")
            arrays["tfidf_data"] = data_arr
            arrays["tfidf_indices"] = np.asarray(csr.indices, dtype=np.int32)
            arrays["tfidf_indptr"] = np.asarray(csr.indptr, dtype=np.int32)
            arrays["tfidf_shape"] = np.asarray(csr.shape, dtype=np.int64)

        for key, arr in arrays.items():
            if arr.dtype == object:
                raise ValueError(f"Refusing to persist object-dtype array: {key}")

        ngram_range = getattr(self.vectorizer, "ngram_range", (1, 4))
        dtype_val = getattr(self.vectorizer, "dtype", np.float32)
        dtype_name = "float32" if np.dtype(dtype_val) == np.float32 else "float64"

        meta = {
            "format": _PORTABLE_FORMAT,
            "version": 1,
            "stopwords": sorted(self.stopwords),
            "doc_count": len(self._doc_indices),
            "has_tfidf_matrix": has_matrix,
            "vectorizer_params": {
                "max_features": getattr(self.vectorizer, "max_features", 5000),
                "lowercase": bool(getattr(self.vectorizer, "lowercase", True)),
                "ngram_range": [int(ngram_range[0]), int(ngram_range[1])],
                "dtype": dtype_name,
                "sublinear_tf": bool(getattr(self.vectorizer, "sublinear_tf", True)),
                "norm": getattr(self.vectorizer, "norm", "l2"),
                "use_idf": bool(getattr(self.vectorizer, "use_idf", True)),
                "smooth_idf": bool(getattr(self.vectorizer, "smooth_idf", True)),
                "min_df": getattr(self.vectorizer, "min_df", 1),
                "max_df": getattr(self.vectorizer, "max_df", 1.0),
            },
            "vocabulary": vocabulary,
        }

        tmp_arrays: Optional[Path] = None
        tmp_meta: Optional[Path] = None
        arrays_fd: Optional[int] = None
        meta_fd: Optional[int] = None
        try:
            tmp_arrays, arrays_fd = _create_private_temp_file(arrays_path)
            with os.fdopen(arrays_fd, "wb") as af:
                arrays_fd = None
                np.savez(af, **arrays)
                af.flush()
                os.fsync(af.fileno())

            tmp_meta, meta_fd = _create_private_temp_file(meta_path)
            with os.fdopen(meta_fd, "w", encoding="utf-8", newline="\n") as mf:
                meta_fd = None
                json.dump(meta, mf, ensure_ascii=False, allow_nan=False)
                mf.flush()
                os.fsync(mf.fileno())

            os.replace(tmp_arrays, arrays_path)
            tmp_arrays = None
            os.replace(tmp_meta, meta_path)
            tmp_meta = None
            _fsync_directory(meta_path.parent)
        finally:
            for fd in (arrays_fd, meta_fd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            for leftover in (tmp_arrays, tmp_meta):
                if leftover is not None:
                    try:
                        leftover.unlink(missing_ok=True)
                    except OSError:
                        pass

        logger.info("Portable similarity model saved to %s (.json + .npz)", meta_path.stem)
        return meta_path, arrays_path

    def load_portable_model(self, path: Union[str, Path]) -> bool:
        """Load portable JSON + NPZ similarity model strictly without pickle."""
        meta_path, arrays_path = self._portable_paths(path)
        if not meta_path.is_file() or not arrays_path.is_file():
            logger.error("Portable similarity model files not found: %s", meta_path.name)
            return False

        try:
            meta = json.loads(
                meta_path.read_text(encoding="utf-8"),
                parse_constant=_reject_json_constant,
            )
            if not isinstance(meta, dict) or meta.get("format") != _PORTABLE_FORMAT or meta.get("version") != 1:
                raise ValueError("Unsupported portable similarity model format/version")

            raw_vocab = meta.get("vocabulary")
            if not isinstance(raw_vocab, dict) or not raw_vocab:
                raise ValueError("Invalid vocabulary in portable similarity model")
            vocabulary: Dict[str, int] = {}
            for tok, idx in raw_vocab.items():
                if not isinstance(tok, str) or isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
                    raise ValueError("Invalid vocabulary entry")
                vocabulary[tok] = idx
            if set(vocabulary.values()) != set(range(len(vocabulary))):
                raise ValueError("Vocabulary indices must be contiguous starting at 0")

            params = meta.get("vectorizer_params")
            if not isinstance(params, dict):
                raise ValueError("Invalid vectorizer_params")
            ngram_raw = params.get("ngram_range", [1, 4])
            if (
                not isinstance(ngram_raw, list)
                or len(ngram_raw) != 2
                or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in ngram_raw)
                or ngram_raw[0] > ngram_raw[1]
            ):
                raise ValueError("Invalid ngram_range")
            dtype_name = params.get("dtype", "float32")
            if dtype_name not in ("float32", "float64"):
                raise ValueError("Unsupported dtype")
            dtype_obj = np.float32 if dtype_name == "float32" else np.float64

            max_features = params.get("max_features", 5000)
            if max_features is not None and (
                isinstance(max_features, bool) or not isinstance(max_features, int) or max_features < 1
            ):
                raise ValueError("Invalid max_features")
            norm = params.get("norm", "l2")
            if norm not in (None, "l1", "l2"):
                raise ValueError("Invalid norm")
            min_df = _validate_df_param(params.get("min_df", 1), "min_df")
            max_df = _validate_df_param(params.get("max_df", 1.0), "max_df")
            if type(min_df) is type(max_df) and max_df < min_df:
                raise ValueError("max_df must be >= min_df")
            for flag_name, default_val in (
                ("lowercase", True),
                ("sublinear_tf", True),
                ("use_idf", True),
                ("smooth_idf", True),
            ):
                if not isinstance(params.get(flag_name, default_val), bool):
                    raise ValueError(f"Invalid {flag_name}")

            raw_stopwords = meta.get("stopwords", [])
            if not isinstance(raw_stopwords, list) or any(not isinstance(s, str) for s in raw_stopwords):
                raise ValueError("Invalid stopwords")

            from scipy import sparse as sp

            with np.load(arrays_path, allow_pickle=False) as loaded:
                if "idf" not in loaded or "doc_indices" not in loaded:
                    raise ValueError("Missing required arrays in NPZ")
                idf_arr = np.asarray(loaded["idf"], dtype=np.float64)
                if idf_arr.ndim != 1 or idf_arr.shape[0] != len(vocabulary) or not np.all(np.isfinite(idf_arr)):
                    raise ValueError("Invalid IDF array")
                raw_doc_indices = loaded["doc_indices"]
                if raw_doc_indices.dtype.kind not in ("i", "u"):
                    raise ValueError("doc_indices must have integer dtype")
                doc_indices_arr = np.asarray(raw_doc_indices, dtype=np.int64)
                if doc_indices_arr.ndim != 1:
                    raise ValueError("Invalid doc_indices array")

                has_matrix = bool(meta.get("has_tfidf_matrix", False))
                new_matrix = None
                if has_matrix:
                    for key in ("tfidf_data", "tfidf_indices", "tfidf_indptr", "tfidf_shape"):
                        if key not in loaded:
                            raise ValueError(f"Missing {key} in NPZ")
                    raw_shape = loaded["tfidf_shape"]
                    raw_indices = loaded["tfidf_indices"]
                    raw_indptr = loaded["tfidf_indptr"]
                    for arr_name, raw_arr in (
                        ("tfidf_shape", raw_shape),
                        ("tfidf_indices", raw_indices),
                        ("tfidf_indptr", raw_indptr),
                    ):
                        if raw_arr.dtype.kind not in ("i", "u"):
                            raise ValueError(f"{arr_name} must have integer dtype")
                    shape_arr = np.asarray(raw_shape, dtype=np.int64)
                    if shape_arr.shape != (2,) or shape_arr[0] < 0 or shape_arr[1] != len(vocabulary):
                        raise ValueError("Invalid tfidf_shape")
                    data_arr = np.asarray(loaded["tfidf_data"], dtype=dtype_obj)
                    indices_arr = np.asarray(raw_indices, dtype=np.int32)
                    indptr_arr = np.asarray(raw_indptr, dtype=np.int32)
                    if data_arr.ndim != 1 or not np.all(np.isfinite(data_arr)):
                        raise ValueError("Invalid or non-finite TF-IDF matrix data")
                    if indices_arr.ndim != 1 or indices_arr.shape[0] != data_arr.shape[0]:
                        raise ValueError("Invalid TF-IDF indices shape")
                    if indices_arr.size > 0 and (int(indices_arr.min()) < 0 or int(indices_arr.max()) >= len(vocabulary)):
                        raise ValueError("TF-IDF column index out of bounds")
                    if indptr_arr.ndim != 1 or indptr_arr.shape[0] != shape_arr[0] + 1:
                        raise ValueError("Invalid indptr shape")
                    if int(indptr_arr[0]) != 0 or int(indptr_arr[-1]) != data_arr.shape[0]:
                        raise ValueError("Invalid CSR indptr endpoints")
                    if indptr_arr.shape[0] > 1 and np.any(indptr_arr[1:] < indptr_arr[:-1]):
                        raise ValueError("Non-monotonic CSR indptr")
                    new_matrix = sp.csr_matrix(
                        (data_arr, indices_arr, indptr_arr),
                        shape=(int(shape_arr[0]), int(shape_arr[1])),
                    )
                    if doc_indices_arr.shape[0] != int(shape_arr[0]):
                        raise ValueError("doc_indices length mismatch with TF-IDF rows")

            new_vectorizer = TfidfVectorizer(
                max_features=max_features,
                tokenizer=self._tokenize,
                token_pattern=None,
                lowercase=params.get("lowercase", True),
                ngram_range=(ngram_raw[0], ngram_raw[1]),
                dtype=dtype_obj,
                sublinear_tf=params.get("sublinear_tf", True),
                norm=norm,
                use_idf=params.get("use_idf", True),
                smooth_idf=params.get("smooth_idf", True),
                min_df=min_df,
                max_df=max_df,
                vocabulary=vocabulary,
            )
            new_vectorizer.vocabulary_ = vocabulary
            new_vectorizer.fixed_vocabulary_ = True
            use_idf_flag = bool(params.get("use_idf", True))
            new_vectorizer._tfidf.use_idf = use_idf_flag
            if use_idf_flag:
                new_vectorizer._tfidf.idf_ = idf_arr
                new_vectorizer._tfidf._idf_diag = sp.diags(idf_arr, format="csr")
            new_vectorizer._tfidf.smooth_idf = params.get("smooth_idf", True)
            new_vectorizer._tfidf.sublinear_tf = params.get("sublinear_tf", True)
            new_vectorizer._tfidf.norm = norm

            # Commit state atomically; raw documents are intentionally never persisted.
            self.stopwords = set(raw_stopwords)
            self.vectorizer = new_vectorizer
            self.tfidf_matrix = new_matrix
            self.documents = []
            self._doc_indices = [int(x) for x in doc_indices_arr.tolist()]
            logger.info("Portable similarity model loaded from %s", meta_path.name)
            return True
        except Exception as e:
            logger.error("Failed to load portable similarity model (%s)", type(e).__name__)
            return False

    def save_model(self, path: str) -> None:
        """[DEPRECATED] 保存当前向量化器、语料状态与索引映射（请改用 save_portable_model）。"""
        warnings.warn(
            "SimilarityAnalyzer.save_model() uses pickle and persists raw documents; "
            "it is deprecated. Use save_portable_model() instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        try:
            save_path = Path(path)
            save_path.parent.mkdir(parents=True, exist_ok=True)

            model_data = {
                "vectorizer": self.vectorizer,
                "tfidf_matrix": self.tfidf_matrix,
                "documents": self.documents,
                "stopwords": self.stopwords,
                "_doc_indices": self._doc_indices
            }

            with open(path, "wb") as f:
                pickle.dump(model_data, f)

            logger.info(f"✅ 模型已保存到: {path}")

        except Exception as e:
            logger.error(f"保存模型失败: {e}")

    def load_model(self, path: str, *, allow_unsafe_pickle: bool = False) -> bool:
        """[DEPRECATED] 加载已保存的相似度分析模型及其内部状态（请改用 load_portable_model）。

        出于反序列化安全考虑，默认拒绝调用 pickle.load；仅对本地可信产物显式
        传入 allow_unsafe_pickle=True 方可加载。
        """
        _require_unsafe_pickle(allow_unsafe_pickle, "SimilarityAnalyzer pickle model")
        if not Path(path).exists():
            logger.error(f"模型文件不存在: {path}")
            return False

        try:
            with open(path, "rb") as f:
                model_data = pickle.load(f)

            self.vectorizer = model_data["vectorizer"]
            self.tfidf_matrix = model_data["tfidf_matrix"]
            self.documents = model_data["documents"]
            self.stopwords = model_data.get("stopwords", set())
            # 兼容旧模型：若缺少 _doc_indices，则按当前 documents 顺序回填。
            self._doc_indices = model_data.get("_doc_indices", list(range(len(self.documents))))

            logger.info(f"✅ 模型已加载: {path}")
            return True

        except Exception as e:
            logger.error(f"加载模型失败: {e}")
            return False

    # ==================== 统计分析 ====================

    def get_similarity_statistics(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        统计相似度分布

        参数:
            df: 包含相似度列的 DataFrame

        返回:
            Dict[str, Any]
        """
        allowed_score_cols = {
            "similarity",
            "similarity_to_previous",
            "cosine_similarity",
            "semantic_similarity",
            "edit_similarity",
        }
        similarity_cols = [
            col for col in df.columns
            if col.lower() in allowed_score_cols
            and not pd.api.types.is_bool_dtype(df[col])
        ]

        if not similarity_cols:
            logger.error("DataFrame 中没有相似度列")
            return {}

        stats: Dict[str, Any] = {}

        for col in similarity_cols:
            # 强制转成数值，非法值记为 NaN，避免 describe 统计时报错。
            series = pd.to_numeric(df[col], errors="coerce")
            valid = series.replace([np.inf, -np.inf], np.nan).dropna()

            def rounded_or_none(value: Any) -> Optional[float]:
                try:
                    numeric = float(value)
                except (TypeError, ValueError):
                    return None
                return round(numeric, 4) if np.isfinite(numeric) else None

            stats[col] = {
                "mean": rounded_or_none(valid.mean()) if not valid.empty else None,
                "std": rounded_or_none(valid.std()) if len(valid) > 1 else None,
                "min": rounded_or_none(valid.min()) if not valid.empty else None,
                "max": rounded_or_none(valid.max()) if not valid.empty else None,
                "median": rounded_or_none(valid.median()) if not valid.empty else None,
            }

        logger.info("相似度统计完成")
        return stats


# ==================== 测试代码 ====================
if __name__ == "__main__":
    analyzer = SimilarityAnalyzer()

    df = pd.read_csv("utils/output/result.csv")

    texts = df['title'].values.tolist()
    # print(texts)
    # 训练模型
    analyzer.fit(texts)

    # 两文本相似度
    sim = analyzer.calculate_cosine_similarity("今天天气很好", "天气不错适合散步")
    print(f"相似度: {sim:.4f}")

    # 查找相似文本（返回原始索引）
    results = analyzer.find_similar_texts("天气很好", top_k=3, threshold=0.1)
    print(f"相似文本: {results}")

    # 检测重复
    duplicates = analyzer.detect_duplicates(texts, threshold=0.5)
    print(f"重复文本对: {duplicates}")

    # 聚类
    labels = analyzer.cluster_texts(texts, n_clusters=2)
    print(f"聚类标签(有效文本): {labels}")

    # 批量相似度（reference_column）
    df = pd.DataFrame({
        "title": ["天气很好", "Python教程", "机器学习入门"],
        "ref": ["今天天气不错", "Python 编程", "深度学习基础"]
    })
    out_df = analyzer.batch_calculate_similarity(df, text_column="title", reference_column="ref")
    print(out_df)

    logger.info("测试完成")
